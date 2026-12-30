"""Parent PIN, tokens and the auth dependency, through the FastAPI app (the production entry point).

Test names carry the id of the coverage case they prove (C3, C7, ...).
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute, iter_route_contexts
from fastapi.testclient import TestClient

from dnd import config
from dnd.api.auth import is_loopback_peer
from dnd.config import Settings
from dnd.core import errors as errors_module
from dnd.core import pin as pin_module
from dnd.core.auth import (
    DEFAULT_TOKEN_TTL,
    LAST_USED_WRITE_INTERVAL,
    TOKEN_HEADER,
    TokenScope,
    hash_token,
    issue_token,
    revoke_token,
    validate_token,
)
from dnd.core.errors import AppError
from dnd.core.pin import (
    ARGON2_MEMORY_COST,
    ARGON2_PARALLELISM,
    ARGON2_TIME_COST,
    MAX_CONCURRENT_ARGON2,
    PIN_HASH_SETTING_KEY,
    PIN_MAX_LENGTH,
    PIN_MIN_LENGTH,
    get_pin_hash,
    set_pin_hash,
    verify_pin,
)
from dnd.core.pin_rate_limit import (
    LOCK_DURATION_SECONDS,
    MAX_ATTEMPTS,
    KeyedPinRateLimiter,
    PinRateLimiter,
    client_key,
)
from dnd.db import SCHEMA, TABLES, connect, db_path, init_db
from helpers import local_client, make_app

PIN = "97531864"  # distinctive, so a leak is easy to spot in logs and bodies
OTHER_PIN = "24681357"
LOOPBACK = ("127.0.0.1", 50000)
LAN_PEER = ("192.168.1.20", 50000)
EXEMPT = {
    ("GET", "/api/auth/status"),
    ("POST", "/api/auth/pin/setup"),
    ("POST", "/api/auth/pin/login"),
    ("POST", "/api/auth/pair"),
}
CHILD_ROUTE_PREFIX = "/api/child/"
# The gated picture route takes a parent or a child token (tests/test_files_gate.py).
FILES_ROUTE_PREFIX = "/api/files/"
TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) == {"code", "message"}
    return response.status_code, body["error"]["code"]


@pytest.fixture
def app(settings: Settings, fake_clock: Callable[[], str]) -> Any:
    return make_app(settings, fake_clock)


@pytest.fixture
def host_client(app: Any) -> Iterator[TestClient]:
    """A client on the host itself (loopback peer address), no token."""
    with local_client(app, client=LOOPBACK) as test_client:
        yield test_client


@pytest.fixture
def lan_client(app: Any) -> Iterator[TestClient]:
    """A client on another device of the home network, no token."""
    with local_client(app, client=LAN_PEER) as test_client:
        yield test_client


def _db(test_client: TestClient) -> sqlite3.Connection:
    return connect(test_client.app.state.db_path)  # type: ignore[attr-defined]


def _settings_rows(test_client: TestClient) -> list[tuple[str, str]]:
    conn = _db(test_client)
    try:
        return [(r["key"], r["value"]) for r in conn.execute("SELECT key, value FROM settings")]
    finally:
        conn.close()


def _token_rows(test_client: TestClient) -> list[sqlite3.Row]:
    conn = _db(test_client)
    try:
        return list(conn.execute("SELECT * FROM auth_tokens"))
    finally:
        conn.close()


def _setup(test_client: TestClient, pin: str = PIN) -> str:
    response = test_client.post("/api/auth/pin/setup", json={"pin": pin})
    assert response.status_code == 200, response.text
    assert set(response.json()) == {"token"}
    return str(response.json()["token"])


# --- C17: status ---------------------------------------------------------------------------------


def test_c17_status_reports_only_pin_set(host_client: TestClient) -> None:
    response = host_client.get("/api/auth/status")
    assert response.status_code == 200
    assert response.json() == {"pin_set": False}
    _setup(host_client)
    assert host_client.get("/api/auth/status").json() == {"pin_set": True}


def test_c17_status_needs_no_token_and_works_from_the_lan(lan_client: TestClient) -> None:
    assert lan_client.get("/api/auth/status").json() == {"pin_set": False}


# --- C3: setup is loopback-only, decided by the socket peer address ------------------------------


def test_c3_setup_from_a_non_loopback_peer_is_refused(lan_client: TestClient) -> None:
    response = lan_client.post("/api/auth/pin/setup", json={"pin": PIN})
    assert _err(response) == (403, "pin_setup_loopback_only")
    assert _settings_rows(lan_client) == []
    assert _token_rows(lan_client) == []


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-For": "127.0.0.1"},
        {"Forwarded": "for=127.0.0.1;host=localhost"},
        {"X-Real-IP": "127.0.0.1"},
        {"Host": "127.0.0.1:8420", "X-Forwarded-For": "::1", "X-Real-IP": "::1"},
    ],
)
def test_c3_spoofed_headers_do_not_make_a_lan_peer_loopback(
    lan_client: TestClient, headers: dict[str, str]
) -> None:
    response = lan_client.post("/api/auth/pin/setup", json={"pin": PIN}, headers=headers)
    assert _err(response) == (403, "pin_setup_loopback_only")
    assert lan_client.get("/api/auth/status").json() == {"pin_set": False}


def test_c3_headers_do_not_make_a_loopback_peer_remote(host_client: TestClient) -> None:
    response = host_client.post(
        "/api/auth/pin/setup", json={"pin": PIN}, headers={"X-Forwarded-For": "192.168.1.20"}
    )
    assert response.status_code == 200


@pytest.mark.parametrize("peer", ["127.0.0.9", "::1"])
def test_c3_setup_from_each_loopback_form_is_accepted(
    settings: Settings, fake_clock: Callable[[], str], peer: str
) -> None:
    with local_client(make_app(settings, fake_clock), client=(peer, 1)) as test_client:
        _setup(test_client)


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.255.0.1", True),
        ("::ffff:127.0.0.1", True),
        ("localhost", False),  # a peer address is never a name
        ("::ffff:192.168.1.20", False),
        ("127.0.0.1.evil", False),
    ],
)
def test_c3_is_loopback_peer(host: str, expected: bool) -> None:
    assert is_loopback_peer(host) is expected


# --- C4: setup is refused from anywhere once a PIN exists ----------------------------------------


def test_c4_second_setup_refused_from_loopback_and_lan(app: Any) -> None:
    with local_client(app, client=LOOPBACK) as host:
        _setup(host)
        stored = _settings_rows(host)
        tokens = len(_token_rows(host))
        assert _err(host.post("/api/auth/pin/setup", json={"pin": OTHER_PIN})) == (
            409,
            "pin_already_set",
        )
        lan = local_client(app, client=LAN_PEER)
        # The loopback-only check runs first, so the LAN peer learns nothing about the PIN.
        assert _err(lan.post("/api/auth/pin/setup", json={"pin": OTHER_PIN})) == (
            403,
            "pin_setup_loopback_only",
        )
        assert _settings_rows(host) == stored  # the hash did not change
        assert len(_token_rows(host)) == tokens  # no token issued


def test_c4_setup_refused_when_a_pin_appeared_between_check_and_write(
    host_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dnd.api import auth as auth_api

    real = auth_api.set_first_pin_hash

    def racing(conn: sqlite3.Connection, pin: str) -> bool:
        set_pin_hash(conn, OTHER_PIN)  # the other request wins
        return real(conn, pin)

    monkeypatch.setattr(auth_api, "set_first_pin_hash", racing)
    assert _err(host_client.post("/api/auth/pin/setup", json={"pin": PIN})) == (
        409,
        "pin_already_set",
    )
    assert _token_rows(host_client) == []


# --- C5: PIN format ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pin",
    [
        "123",
        "1234567890123",
        "12a4",
        "12 34",
        " 1234",
        "1234\n",
        "",
        "\uff11\uff12\uff13\uff14",  # full-width digits
        "\u0661\u0662\u0663\u0664",  # Arabic-Indic digits
        "1234\x00",
    ],
)
def test_c5_bad_pin_format_refused_with_422_and_nothing_stored(
    host_client: TestClient, pin: str
) -> None:
    status, code = _err(host_client.post("/api/auth/pin/setup", json={"pin": pin}))
    assert status == 422
    assert code == "pin_format_invalid"
    assert _settings_rows(host_client) == []
    assert _token_rows(host_client) == []


@pytest.mark.parametrize(
    "body",
    [{"pin": 1234}, {"pin": None}, {}, {"pin": "1234", "extra": 1}, {"pin": "1" * 65}],
)
def test_c5_bad_pin_body_refused_with_422(host_client: TestClient, body: dict[str, Any]) -> None:
    assert _err(host_client.post("/api/auth/pin/setup", json=body)) == (422, "invalid_request")
    assert _settings_rows(host_client) == []


# --- C6: argon2id hash only, never echoed ---------------------------------------------------------


def test_c6_pin_stored_only_as_argon2id_hash_and_never_leaked(
    app: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    bodies: list[str] = []
    with local_client(app, client=LOOPBACK) as host:
        setup = host.post("/api/auth/pin/setup", json={"pin": PIN})
        bodies.append(setup.text)
        rows = _settings_rows(host)
        assert [k for k, _ in rows] == [PIN_HASH_SETTING_KEY]
        stored = rows[0][1]
        assert stored.startswith("$argon2id$")
        assert f"m={ARGON2_MEMORY_COST},t={ARGON2_TIME_COST},p={ARGON2_PARALLELISM}" in stored
        assert verify_pin(PIN, stored)
        for pin in (OTHER_PIN, PIN):
            bodies.append(host.post("/api/auth/pin/login", json={"pin": pin}).text)
        bodies.append(host.post("/api/auth/pin/setup", json={"pin": PIN}).text)
        bodies.append(host.get("/api/auth/status").text)
        bodies.append(host.post("/api/auth/pin/login", json={"pin": PIN + "x"}).text)
        # The raw database holds the hash but never the PIN itself.
        raw = Path(host.app.state.db_path).read_bytes()  # type: ignore[attr-defined]
    salt_and_hash = stored.rsplit("$", 2)[-2:]
    log_text = "\n".join(r.getMessage() for r in caplog.records)
    for text in [*bodies, log_text]:
        assert PIN not in text
        assert stored not in text
        for part in salt_and_hash:
            assert part not in text
    assert PIN.encode() not in raw


# --- C7: wrong PINs, rate limit, lockout keyed by peer -------------------------------------------


def test_c7_wrong_pin_is_401_and_right_pin_gives_a_token(host_client: TestClient) -> None:
    _setup(host_client)
    status, code = _err(host_client.post("/api/auth/pin/login", json={"pin": OTHER_PIN}))
    assert (status, code) == (401, "pin_invalid")
    response = host_client.post("/api/auth/pin/login", json={"pin": PIN})
    assert response.status_code == 200
    assert set(response.json()) == {"token"}


def test_c7_login_before_setup_is_pin_not_set(lan_client: TestClient) -> None:
    assert _err(lan_client.post("/api/auth/pin/login", json={"pin": PIN})) == (412, "pin_not_set")


def test_c7_repeated_wrong_pins_lock_the_client_out(app: Any) -> None:
    with local_client(app, client=LOOPBACK) as host:
        _setup(host)
        lan = local_client(app, client=LAN_PEER)
        for _ in range(MAX_ATTEMPTS - 1):
            assert _err(lan.post("/api/auth/pin/login", json={"pin": OTHER_PIN})) == (
                401,
                "pin_invalid",
            )
        locked = lan.post("/api/auth/pin/login", json={"pin": OTHER_PIN})
        assert _err(locked) == (423, "pin_locked")
        assert int(locked.headers["Retry-After"]) > 0
        # Locked out even with the right PIN, and no token is issued.
        tokens = len(_token_rows(host))
        right = lan.post("/api/auth/pin/login", json={"pin": PIN})
        assert _err(right) == (423, "pin_locked")
        assert int(right.headers["Retry-After"]) > 0
        assert len(_token_rows(host)) == tokens
        # Spoofed forwarding headers do not move the client to another bucket.
        spoofed = lan.post(
            "/api/auth/pin/login",
            json={"pin": PIN},
            headers={"X-Forwarded-For": "192.168.1.99", "X-Real-IP": "192.168.1.99"},
        )
        assert _err(spoofed) == (423, "pin_locked")
        # The limiter is keyed by peer address: the host itself can still sign in.
        assert host.post("/api/auth/pin/login", json={"pin": PIN}).status_code == 200
        other_lan = local_client(app, client=("192.168.1.21", 50000))
        assert other_lan.post("/api/auth/pin/login", json={"pin": PIN}).status_code == 200


def test_c7_lockout_ends_after_its_duration(app: Any) -> None:
    now = [1000.0]
    app.state.pin_limiter = KeyedPinRateLimiter(clock=lambda: now[0])
    with local_client(app, client=LOOPBACK) as host:
        _setup(host)
        for _ in range(MAX_ATTEMPTS):
            host.post("/api/auth/pin/login", json={"pin": OTHER_PIN})
        now[0] += LOCK_DURATION_SECONDS - 1
        locked = host.post("/api/auth/pin/login", json={"pin": PIN})
        assert _err(locked) == (423, "pin_locked")
        assert locked.headers["Retry-After"] == "1"
        now[0] += 1
        assert host.post("/api/auth/pin/login", json={"pin": PIN}).status_code == 200


def test_c7_keyed_limiter_keeps_locked_buckets_when_pruning() -> None:
    keyed = KeyedPinRateLimiter(max_keys=3)
    locked = keyed.for_client("192.168.1.30")
    for _ in range(MAX_ATTEMPTS):
        locked.record_failed_attempt()
    assert locked.is_locked()
    for i in range(20):
        keyed.for_client(f"10.0.0.{i}").record_failed_attempt()
    assert keyed.for_client("192.168.1.30") is locked
    assert keyed.for_client("192.168.1.30").is_locked()
    assert len(keyed) <= 4


def test_c7_keyed_limiter_never_prunes_a_bucket_in_use() -> None:
    keyed = KeyedPinRateLimiter(max_keys=2)
    with keyed.attempt("192.168.1.30") as in_use:
        for i in range(10):
            keyed.for_client(f"10.0.0.{i}")
        assert keyed.for_client("192.168.1.30") is in_use


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("192.168.1.20", "192.168.1.20"),
        ("::ffff:192.168.1.20", "192.168.1.20"),
        ("2001:db8::10", "2001:db8::/64"),
        ("2001:db8::ffff:abcd:1", "2001:db8::/64"),
        ("2001:db8:0:1::10", "2001:db8:0:1::/64"),
        ("fe80::1%3", "fe80::/64"),
        ("unknown", "unknown"),
    ],
)
def test_c7_limiter_key_is_ipv4_address_or_ipv6_slash_64(address: str, key: str) -> None:
    assert client_key(address) == key


def test_c7_ipv6_client_cannot_rotate_addresses_inside_its_64(app: Any) -> None:
    with local_client(app, client=LOOPBACK) as host:
        _setup(host)
        first = local_client(app, client=("2001:db8::10", 50000))
        for _ in range(MAX_ATTEMPTS):
            first.post("/api/auth/pin/login", json={"pin": OTHER_PIN})
        same_64 = local_client(app, client=("2001:db8::20", 50000))
        assert _err(same_64.post("/api/auth/pin/login", json={"pin": PIN})) == (423, "pin_locked")
        other_64 = local_client(app, client=("2001:db8:0:1::20", 50000))
        assert other_64.post("/api/auth/pin/login", json={"pin": PIN}).status_code == 200


# --- C24: the wrong-PIN budget holds under concurrency; argon2 work is bounded -------------------


class CountingHasher:
    """Wraps the real argon2 hasher: counts verifications and the most that ran at once."""

    def __init__(self, real: Any, extra_delay: float = 0.0) -> None:
        self.real = real
        self.extra_delay = extra_delay
        self.verifications = 0
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def _run(self, fn: Callable[[], Any], *, verify: bool) -> Any:
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            if verify:
                self.verifications += 1
        try:
            time.sleep(self.extra_delay)
            return fn()
        finally:
            with self._lock:
                self.active -= 1

    def verify(self, stored: str, pin: str) -> bool:
        return bool(self._run(lambda: self.real.verify(stored, pin), verify=True))

    def hash(self, pin: str) -> str:
        return str(self._run(lambda: self.real.hash(pin), verify=False))


@pytest.fixture
def hasher_spy(monkeypatch: pytest.MonkeyPatch) -> CountingHasher:
    spy = CountingHasher(pin_module._HASHER)
    monkeypatch.setattr(pin_module, "_HASHER", spy)
    return spy


def _burst(clients: list[TestClient], pin: str) -> list[int]:
    """Send one login per client, all released at the same moment; returns the statuses."""
    barrier = threading.Barrier(len(clients))

    def one(test_client: TestClient) -> int:
        barrier.wait()
        return test_client.post("/api/auth/pin/login", json={"pin": pin}).status_code

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        return list(pool.map(one, clients))


def test_c24_simultaneous_wrong_pins_from_one_peer_stay_within_the_budget(
    app: Any, hasher_spy: CountingHasher
) -> None:
    with local_client(app, client=LOOPBACK) as host:
        _setup(host)
        tokens = len(_token_rows(host))
        lan = local_client(app, client=LAN_PEER)
        statuses = _burst([lan] * 30, OTHER_PIN)
        assert hasher_spy.verifications == MAX_ATTEMPTS
        assert sorted(statuses) == [401] * (MAX_ATTEMPTS - 1) + [423] * (31 - MAX_ATTEMPTS)
        # The right PIN arriving in a burst after the budget is spent is refused like the rest.
        assert _burst([lan] * 10, PIN) == [423] * 10
        assert hasher_spy.verifications == MAX_ATTEMPTS
        assert len(_token_rows(host)) == tokens


def test_c24_anchor_without_serialization_the_spy_sees_extra_verifications(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Proves the instrument above can fail: with the per-client serialization removed, the same
    # kind of burst runs more verifications than the budget.
    spy = CountingHasher(pin_module._HASHER, extra_delay=0.05)
    monkeypatch.setattr(pin_module, "_HASHER", spy)

    @contextmanager
    def unserialized(self: KeyedPinRateLimiter, key: str) -> Iterator[PinRateLimiter]:
        yield self.for_client(key)

    monkeypatch.setattr(KeyedPinRateLimiter, "attempt", unserialized)
    with local_client(app, client=LOOPBACK) as host:
        _setup(host)
        _burst([local_client(app, client=LAN_PEER)] * 12, OTHER_PIN)
    assert spy.verifications > MAX_ATTEMPTS


def test_c24_argon2_work_is_bounded_across_peers(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    spy = CountingHasher(pin_module._HASHER, extra_delay=0.05)
    monkeypatch.setattr(pin_module, "_HASHER", spy)
    with local_client(app, client=LOOPBACK) as host:
        _setup(host)
        peers = [local_client(app, client=(f"192.168.1.{100 + i}", 50000)) for i in range(12)]
        assert _burst(peers, OTHER_PIN) == [401] * 12
    assert spy.verifications == 12
    assert spy.max_active == MAX_CONCURRENT_ARGON2


def test_c24_anchor_the_concurrency_spy_sees_overlap(monkeypatch: pytest.MonkeyPatch) -> None:
    # With the bound lifted the same spy records more than MAX_CONCURRENT_ARGON2 at once.
    spy = CountingHasher(pin_module._HASHER, extra_delay=0.05)
    monkeypatch.setattr(pin_module, "_HASHER", spy)
    monkeypatch.setattr(pin_module, "_ARGON2_SLOTS", threading.BoundedSemaphore(100))
    stored = pin_module.hash_pin(PIN)
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: pin_module.verify_pin(OTHER_PIN, stored), range(8)))
    assert spy.max_active > MAX_CONCURRENT_ARGON2


# --- C8: tokens ----------------------------------------------------------------------------------


def test_c8_token_shape_hash_scope_and_expiry(host_client: TestClient) -> None:
    tokens = [_setup(host_client)]
    login = host_client.post("/api/auth/pin/login", json={"pin": PIN})
    tokens.append(login.json()["token"])
    rows = {r["token_hash"]: r for r in _token_rows(host_client)}
    assert len(rows) == 2
    for token in tokens:
        assert TOKEN_SHAPE.fullmatch(token)
        assert len(base64.urlsafe_b64decode(token + "=")) == 32
        row = rows[hashlib.sha256(token.encode()).hexdigest()]
        assert row["scope"] == "parent"
        created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
        expires = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
        assert expires - created == timedelta(hours=24) == DEFAULT_TOKEN_TTL
        assert row["revoked_at"] is None
    raw = Path(host_client.app.state.db_path).read_bytes()  # type: ignore[attr-defined]
    for token in tokens:
        assert token.encode() not in raw
    assert tokens[0] != tokens[1]


def test_c8_token_from_setup_opens_parent_routes(host_client: TestClient) -> None:
    token = _setup(host_client)
    assert _err(host_client.get("/api/campaigns")) == (401, "auth_required")
    response = host_client.get("/api/campaigns", headers={TOKEN_HEADER: token})
    assert response.status_code == 200
    assert response.json() == []
    created = host_client.post(
        "/api/campaigns", json={"name": "Adventure 1"}, headers={TOKEN_HEADER: token}
    )
    assert created.status_code == 201


def test_c8_last_used_is_written_at_most_once_a_minute(host_client: TestClient) -> None:
    conn = _db(host_client)
    try:
        start = datetime(2026, 1, 1, tzinfo=UTC)
        issued = issue_token(conn, TokenScope.parent, now=start)

        def last_used() -> str | None:
            row = conn.execute(
                "SELECT last_used_at FROM auth_tokens WHERE token_hash = ?", (issued.token_hash,)
            ).fetchone()
            return None if row is None else row["last_used_at"]

        validate_token(conn, issued.token, now=start)
        assert last_used() == "2026-01-01T00:00:00Z"
        validate_token(conn, issued.token, now=start + LAST_USED_WRITE_INTERVAL / 2)
        assert last_used() == "2026-01-01T00:00:00Z"  # no write inside the interval
        validate_token(conn, issued.token, now=start + LAST_USED_WRITE_INTERVAL)
        assert last_used() == "2026-01-01T00:01:00Z"
    finally:
        conn.close()


def _insert_dead_tokens(path: Path) -> tuple[str, str]:
    conn = connect(path)
    try:
        expired = issue_token(conn, TokenScope.parent, now=datetime.now(UTC) - timedelta(days=2))
        revoked = issue_token(conn, TokenScope.parent)
        revoke_token(conn, revoked.token_hash)
        return expired.token_hash, revoked.token_hash
    finally:
        conn.close()


def test_c8_expired_and_revoked_rows_are_deleted_at_startup_and_sign_in(
    settings: Settings, data_dir: Path, fake_clock: Callable[[], str]
) -> None:
    init_db(db_path(data_dir))
    dead = set(_insert_dead_tokens(db_path(data_dir)))
    with local_client(make_app(settings, fake_clock), client=LOOPBACK) as host:
        assert {r["token_hash"] for r in _token_rows(host)}.isdisjoint(dead)  # startup
        live = hash_token(_setup(host))
        dead = set(_insert_dead_tokens(host.app.state.db_path))  # type: ignore[attr-defined]
        login = host.post("/api/auth/pin/login", json={"pin": PIN})
        hashes = {r["token_hash"] for r in _token_rows(host)}
    assert hashes == {live, hash_token(login.json()["token"])}


# --- C9: every /api route needs a parent token (enumerated from the app) -------------------------


def _all_routes(app: Any) -> list[tuple[str, str]]:
    """Every (method, full path) the app serves, flattened through included routers.

    Anything that is not a plain API route (a mount, a websocket, a raw Starlette route) would
    bypass the dependency system, so it fails here until this test is taught about it.
    """
    out = []
    for context in iter_route_contexts(app.routes):
        if isinstance(context.original_route, APIWebSocketRoute):
            # The one WebSocket route authenticates in its first message (tests/test_ws.py).
            assert context.path == "/ws", context
            continue
        assert isinstance(context.original_route, APIRoute), context
        assert context.path is not None
        for method in sorted(context.methods or ()):
            out.append((method, context.path))
    return out


def _guarded_routes(app: Any) -> list[tuple[str, str]]:
    return [
        (method, path)
        for method, path in _all_routes(app)
        if path.startswith("/api") and (method, path) not in EXEMPT
    ]


def _fill(path: str) -> str:
    return re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: "adventure-1" if m[1] == "cid" else "x", path)


def _bad_tokens(test_client: TestClient) -> dict[str, tuple[dict[str, str], int, str]]:
    conn = _db(test_client)
    try:
        past = datetime.now(UTC) - timedelta(hours=25)
        expired = issue_token(conn, TokenScope.parent, now=past).token
        revoked = issue_token(conn, TokenScope.parent).token
        revoke_token(conn, hash_token(revoked))
        child = issue_token(conn, TokenScope.child, campaign_id="adventure-1").token
    finally:
        conn.close()
    unknown = "A" * 43
    return {
        "missing": ({}, 401, "auth_required"),
        "empty": ({TOKEN_HEADER: ""}, 401, "auth_required"),
        "blank": ({TOKEN_HEADER: "   "}, 401, "auth_required"),
        "short": ({TOKEN_HEADER: "abc"}, 401, "auth_invalid"),
        "bad_chars": ({TOKEN_HEADER: "A" * 42 + "!"}, 401, "auth_invalid"),
        "too_long": ({TOKEN_HEADER: "A" * 5000}, 401, "auth_invalid"),
        "sql": ({TOKEN_HEADER: "' OR '1'='1"}, 401, "auth_invalid"),
        "unknown": ({TOKEN_HEADER: unknown}, 401, "auth_invalid"),
        "expired": ({TOKEN_HEADER: expired}, 401, "auth_invalid"),
        "revoked": ({TOKEN_HEADER: revoked}, 401, "auth_invalid"),
        "child_scope": ({TOKEN_HEADER: child}, 403, "auth_scope_forbidden"),
        "hash_not_token": ({TOKEN_HEADER: hash_token(unknown)}, 401, "auth_invalid"),
    }


def test_c9_every_api_route_refuses_bad_tokens(anon_client: TestClient) -> None:
    app = anon_client.app
    routes = _guarded_routes(app)
    # Not vacuous: the known campaign and session routes are in the enumerated set.
    assert ("GET", "/api/campaigns") in routes
    assert ("POST", "/api/campaigns") in routes
    assert ("GET", "/api/campaigns/{cid}") in routes
    assert ("POST", "/api/campaigns/{cid}/sessions") in routes
    assert ("GET", "/api/sessions/current") in routes
    # Every exempt route exists (a renamed route must not leave a stale exemption).
    assert set(_all_routes(app)) >= EXEMPT
    assert ("GET", "/api/child/view") in routes
    for name, (headers, status, code) in _bad_tokens(anon_client).items():
        for method, path in routes:
            expected = (status, code)
            if name == "child_scope" and path.startswith((CHILD_ROUTE_PREFIX, FILES_ROUTE_PREFIX)):
                # The right scope for a child route, but bound to no open session: refused all
                # the same (a parent token there is 403; tests/test_child_view.py).
                expected = (401, "auth_invalid")
            response = anon_client.request(method, _fill(path), headers=headers, json={})
            assert _err(response) == expected, (name, method, path)


def test_c9_enumeration_catches_an_unguarded_route(
    settings: Settings, fake_clock: Callable[[], str]
) -> None:
    # Anchor: the enumeration sees a route added without the guard, and that route answers 200,
    # so test_c9_every_api_route_refuses_bad_tokens would go red on it.
    from fastapi import APIRouter

    app = make_app(settings, fake_clock)
    probe = APIRouter(prefix="/api/probe")
    probe.add_api_route("/open", lambda: {"ok": True}, methods=["GET"])
    app.include_router(probe)
    with local_client(app) as test_client:
        assert ("GET", "/api/probe/open") in _guarded_routes(app)
        assert test_client.get("/api/probe/open").status_code == 200


def test_c9_auth_runs_before_id_validation(anon_client: TestClient) -> None:
    # An invalid id without a token is a 401, not a 400 that reveals the id rule.
    assert _err(anon_client.get("/api/campaigns/Not%20An%20Id")) == (401, "auth_required")


def test_c9_only_frontend_pages_live_outside_api(anon_client: TestClient) -> None:
    others = [(m, p) for m, p in _all_routes(anon_client.app) if not p.startswith("/api")]
    assert sorted(others) == sorted(
        ("GET", p)
        for p in (
            "/",
            "/parent",
            "/parent/{rest:path}",
            "/child",
            "/child/{rest:path}",
            "/assets/{rest:path}",
        )
    )
    # No interactive docs or schema on the network.
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert anon_client.get(path).status_code == 404


def test_c9_valid_parent_token_passes(client: TestClient) -> None:
    for method, path in [("GET", "/api/campaigns"), ("GET", "/api/sessions/current")]:
        status = client.request(method, path).status_code
        assert status not in (401, 403)


# --- C10: only the header ------------------------------------------------------------------------


def test_c10_token_outside_the_header_is_ignored(client: TestClient) -> None:
    token = client.headers.pop(TOKEN_HEADER)
    assert client.get("/api/campaigns", headers={TOKEN_HEADER: token}).status_code == 200
    for query in ("token", "X-Dnd-Token", "x_dnd_token", "x-dnd-token", "access_token"):
        response = client.get("/api/campaigns", params={query: token})
        assert _err(response) == (401, "auth_required"), query
    assert _err(client.get("/api/campaigns", headers={"Authorization": f"Bearer {token}"})) == (
        401,
        "auth_required",
    )
    client.cookies.set("X-Dnd-Token", token)
    assert _err(client.get("/api/campaigns")) == (401, "auth_required")


# --- C11: the database ----------------------------------------------------------------------------


def _schema(path: Path) -> list[tuple[str, str]]:
    conn = sqlite3.connect(path)
    try:
        return list(conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name"))
    finally:
        conn.close()


def test_c11_tables_created_idempotently_in_the_data_dir(data_dir: Path, tmp_path: Path) -> None:
    path = db_path(data_dir)
    assert path == data_dir / "app.db"
    init_db(path)
    first = _schema(path)
    assert {n for n, _ in first if not n.startswith("sqlite_")} == set(TABLES)
    conn = connect(path)
    try:
        set_pin_hash(conn, PIN)
    finally:
        conn.close()
    init_db(path)
    assert _schema(path) == first
    conn = connect(path)
    try:
        assert get_pin_hash(conn) is not None  # a second start keeps the data
        with pytest.raises(sqlite3.IntegrityError), conn:
            conn.execute(
                "INSERT INTO auth_tokens (token_hash, scope, created_at, expires_at) "
                "VALUES ('h', 'admin', 'x', 'y')"
            )
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(auth_tokens)")}
        assert {"campaign_id", "session_id", "seat", "last_used_at", "revoked_at"} <= columns
    finally:
        conn.close()
    # A data directory that does not exist yet is created.
    fresh = tmp_path / "new" / "data"
    init_db(db_path(fresh))
    assert (fresh / "app.db").is_file()
    assert len(SCHEMA) == 3


def test_c11_app_startup_creates_db_under_configured_data_dir(
    settings: Settings, data_dir: Path, fake_clock: Callable[[], str]
) -> None:
    for _ in range(2):
        with local_client(make_app(settings, fake_clock), client=LOOPBACK) as test_client:
            assert test_client.app.state.db_path == data_dir / "app.db"  # type: ignore[attr-defined]
            assert test_client.get("/api/auth/status").status_code == 200
    assert (data_dir / "app.db").is_file()
    assert data_dir.resolve() != config.DEFAULT_DATA_DIR.resolve()


# --- C13, C14: the stub is gone; the earlier error classes are kept -----------------------------


def test_c13_auth_stub_is_deleted_and_unreferenced() -> None:
    assert importlib.util.find_spec("dnd.api.auth_stub") is None
    src = config.REPO_ROOT / "src"
    offenders = [p for p in src.rglob("*.py") if "auth_stub" in p.read_text(encoding="utf-8")]
    assert offenders == []


STEP1_ERRORS = {
    "InvalidIdError": ("invalid_id", 400),
    "PathOutsideDataError": ("path_outside_data", 400),
    "InvalidNameError": ("invalid_name", 422),
    "NotFoundError": ("not_found", 404),
    "CampaignNotFoundError": ("campaign_not_found", 404),
    "SessionNotFoundError": ("session_not_found", 404),
    "NoOpenSessionError": ("no_open_session", 404),
    "SessionAlreadyOpenError": ("session_already_open", 409),
    "SessionEndedError": ("session_ended", 409),
    "InvalidEventError": ("invalid_event", 400),
    "EventLogCorruptError": ("event_log_corrupt", 500),
}


def test_c14_step1_error_classes_and_codes_are_kept() -> None:
    assert AppError.code == "app_error"
    assert AppError.status == 400
    for name, (code, status) in STEP1_ERRORS.items():
        cls = getattr(errors_module, name)
        assert issubclass(cls, AppError)
        assert (cls.code, cls.status) == (code, status), name
        err = cls("message")
        assert (err.code, err.status, err.message, err.headers) == (code, status, "message", None)
    assert issubclass(errors_module.CampaignNotFoundError, errors_module.NotFoundError)


# --- C18 support: the frontend mirrors the PIN rule ----------------------------------------------


COMPONENTS = config.REPO_ROOT / "frontend" / "src" / "parent" / "components"


def test_c18_frontend_pin_limits_match_backend() -> None:
    text = (COMPONENTS / "pinForm.ts").read_text(encoding="utf-8")
    assert re.search(rf"export const PIN_MIN = {PIN_MIN_LENGTH};", text)
    assert re.search(rf"export const PIN_MAX = {PIN_MAX_LENGTH};", text)
    # One source on the frontend: the components import the limits instead of redefining them.
    for component in ("PinSetup.tsx", "PinLogin.tsx"):
        source = (COMPONENTS / component).read_text(encoding="utf-8")
        assert "const PIN_M" not in source
        assert 'from "./pinForm"' in source


def test_c18_frontend_sends_the_header_the_backend_reads() -> None:
    # One name per side (core/auth.py and shared/api.ts); this keeps them equal.
    text = (config.REPO_ROOT / "frontend" / "src" / "shared" / "api.ts").read_text(encoding="utf-8")
    found = re.findall(r'export const TOKEN_HEADER\s*=\s*"([^"]+)"', text)
    assert found == [TOKEN_HEADER]
