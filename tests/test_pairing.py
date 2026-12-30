"""Pairing codes and child tokens, through the FastAPI app with real HTTP calls.

Test names carry the id of the coverage case they prove (C1..C8). Time is controlled: the auth
clock (code and token expiry) is a :class:`FakeNow` and the pairing limiter runs on a
:class:`FakeMonotonic`.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

from dnd.api import auth as auth_api
from dnd.api.auth_dep import Child
from dnd.config import Settings
from dnd.core import pairing
from dnd.core.auth import (
    DEFAULT_TOKEN_TTL,
    TOKEN_HEADER,
    TOKEN_RE,
    TokenScope,
    hash_token,
    issue_token,
    revoke_token,
)
from dnd.core.pairing import (
    CANCEL_AFTER_FAILURES,
    CANCEL_WINDOW_SECONDS,
    CODE_TTL,
    GLOBAL_MAX_FAILURES_PER_MINUTE,
    GLOBAL_WINDOW_SECONDS,
    PAIR_LOCK_SECONDS,
    PAIR_MAX_ATTEMPTS,
    CodeSpaceExhaustedError,
    PairRateLimiter,
    format_time,
    generate_code,
    issue_code,
    redeem_code,
)
from dnd.db import connect
from helpers import (
    EIGHT_PLAYERS,
    EIGHT_SEATS,
    PARTY_OPTIONS,
    FakeMonotonic,
    FakeNow,
    append_event,
    local_client,
    make_app,
    open_session,
)

LOOPBACK = ("127.0.0.1", 50000)
CHILD_A_PEER = ("192.168.1.30", 50000)
CHILD_B_PEER = ("192.168.1.31", 50000)
CODE_SHAPE = re.compile(r"^[0-9]{4}$")
PAIRING_CODES = "/api/auth/pairing-codes"
PAIR = "/api/auth/pair"
CHILD_PROBE = "/api/probe/child"
CHILD_ROUTE_PREFIX = "/api/child/"
# The gated picture route takes a parent or a child token (tests/test_files_gate.py).
FILES_ROUTE_PREFIX = "/api/files/"
NO_TOKEN_ROUTES = {
    ("GET", "/api/auth/status"),
    ("POST", "/api/auth/pin/setup"),
    ("POST", "/api/auth/pin/login"),
    ("POST", "/api/auth/pair"),
}


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) == {"code", "message"}
    return response.status_code, body["error"]["code"]


@pytest.fixture
def now() -> FakeNow:
    return FakeNow()


@pytest.fixture
def mono() -> FakeMonotonic:
    return FakeMonotonic()


def _add_child_probe(app: FastAPI) -> None:
    """A route that requires a child token (the real child routes arrive in Steps 4 and 5)."""

    def probe(subject: Child) -> dict[str, Any]:
        return {"seat": subject.seat, "session_id": subject.session_id}

    app.add_api_route(CHILD_PROBE, probe, methods=["GET"])


@pytest.fixture
def app(
    settings: Settings, fake_clock: Callable[[], str], now: FakeNow, mono: FakeMonotonic
) -> FastAPI:
    application = make_app(settings, fake_clock, auth_now=now)
    application.state.pair_limiter = PairRateLimiter(clock=mono)
    _add_child_probe(application)
    return application


def _parent_token(app: FastAPI, now: FakeNow) -> str:
    conn = connect(app.state.db_path)
    try:
        return issue_token(conn, TokenScope.parent, now=now()).token
    finally:
        conn.close()


@pytest.fixture
def parent(app: FastAPI, now: FakeNow) -> Iterator[TestClient]:
    """The parent on the host, signed in."""
    with local_client(app, client=LOOPBACK) as test_client:
        test_client.headers[TOKEN_HEADER] = _parent_token(app, now)
        yield test_client


@pytest.fixture
def session(parent: TestClient) -> tuple[str, str]:
    """A per-child session with a player in every seat (codes are issued only for seats with a
    player; tests/test_lobby.py covers that refusal)."""
    return open_session(parent, options=EIGHT_SEATS, players=EIGHT_PLAYERS)


@pytest.fixture
def party_session(parent: TestClient) -> tuple[str, str]:
    """A party session (one shared screen): codes are issued only for ``party``."""
    return open_session(parent, options=PARTY_OPTIONS, players=EIGHT_PLAYERS[:2])


def _device(app: FastAPI, peer: tuple[str, int] = CHILD_A_PEER) -> TestClient:
    """A child device on the home network (the app is already started by ``parent``)."""
    return local_client(app, client=peer)


def _code(parent: TestClient, seat: str = "p1") -> str:
    response = parent.post(PAIRING_CODES, json={"seat": seat})
    assert response.status_code == 200, response.text
    return str(response.json()["code"])


def _pair(device: TestClient, code: str) -> Any:
    return device.post(PAIR, json={"code": code})


def _db_rows(app: FastAPI, sql: str, *args: object) -> list[sqlite3.Row]:
    conn = connect(app.state.db_path)
    try:
        return list(conn.execute(sql, args))
    finally:
        conn.close()


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 10000:04d}"


# --- C1: issuing codes ----------------------------------------------------------------------------


def test_c1_parent_gets_a_code_bound_to_the_open_session_and_seat(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    response = parent.post(PAIRING_CODES, json={"seat": "p2"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"code", "expires_at"}
    assert CODE_SHAPE.fullmatch(body["code"])
    assert body["expires_at"] == format_time(now() + CODE_TTL)
    rows = _db_rows(app, "SELECT * FROM pairing_codes")
    assert len(rows) == 1
    row = rows[0]
    assert (row["code"], row["campaign_id"], row["session_id"], row["seat"]) == (
        body["code"],
        *session,
        "p2",
    )
    assert row["used_at"] is None


@pytest.mark.parametrize("seat", ["p1", "p8"])
def test_c1_every_seat_form_is_accepted(
    parent: TestClient, session: tuple[str, str], seat: str
) -> None:
    assert parent.post(PAIRING_CODES, json={"seat": seat}).status_code == 200


def test_c1_the_party_seat_is_accepted_in_a_party_session(
    parent: TestClient, party_session: tuple[str, str]
) -> None:
    assert parent.post(PAIRING_CODES, json={"seat": "party"}).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"seat": "p0"},
        {"seat": "p9"},
        {"seat": "p10"},
        {"seat": "P1"},
        {"seat": "Party"},
        {"seat": "party "},
        {"seat": " p1"},
        {"seat": "p1\n"},
        {"seat": ""},
        {"seat": "x" * 5000},
        {"seat": 1},
        {"seat": None},
        {"seat": ["p1"]},
        {},
        {"seat": "p1", "extra": 1},
    ],
)
def test_c1_seat_outside_the_format_is_422(
    app: FastAPI, parent: TestClient, session: tuple[str, str], body: dict[str, Any]
) -> None:
    assert _err(parent.post(PAIRING_CODES, json=body)) == (422, "invalid_request")
    assert _db_rows(app, "SELECT * FROM pairing_codes") == []


def test_c1_no_open_session_is_refused_with_a_stable_code(parent: TestClient) -> None:
    assert _err(parent.post(PAIRING_CODES, json={"seat": "p1"})) == (404, "no_open_session")


def test_c1_after_the_session_ends_codes_are_refused(
    parent: TestClient, session: tuple[str, str]
) -> None:
    append_event(parent, *session, "session_ended")
    assert _err(parent.post(PAIRING_CODES, json={"seat": "p1"})) == (404, "no_open_session")


def test_c1_c6_issuing_needs_a_parent_token(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    device = _device(app)
    assert _err(device.post(PAIRING_CODES, json={"seat": "p1"})) == (401, "auth_required")
    child_token = _pair(device, _code(parent)).json()["token"]
    response = device.post(PAIRING_CODES, json={"seat": "p1"}, headers={TOKEN_HEADER: child_token})
    assert _err(response) == (403, "auth_scope_forbidden")


def test_c1_a_new_code_for_a_seat_replaces_its_unused_code(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draws = iter(["1111", "2222", "3333"])
    monkeypatch.setattr(pairing, "generate_code", lambda: next(draws))
    first = _code(parent, "p1")
    other_seat = _code(parent, "p2")
    second = _code(parent, "p1")
    assert (first, other_seat, second) == ("1111", "2222", "3333")
    codes = {r["code"]: r["seat"] for r in _db_rows(app, "SELECT code, seat FROM pairing_codes")}
    assert codes == {"2222": "p2", "3333": "p1"}
    device = _device(app)
    assert _err(_pair(device, first)) == (401, "pair_code_invalid")
    assert _pair(device, second).json()["seat"] == "p1"
    assert _pair(_device(app, CHILD_B_PEER), other_seat).json()["seat"] == "p2"


# --- C2: single use -------------------------------------------------------------------------------


def test_c2_a_code_works_exactly_once(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    code = _code(parent)
    first = _pair(_device(app), code)
    assert first.status_code == 200
    assert _err(_pair(_device(app), code)) == (401, "pair_code_invalid")
    assert _err(_pair(_device(app, CHILD_B_PEER), code)) == (401, "pair_code_invalid")
    assert len(_db_rows(app, "SELECT * FROM auth_tokens WHERE scope = 'child'")) == 1


def test_c2_racing_requests_for_one_code_pair_exactly_one_device(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    code = _code(parent)
    devices = [_device(app, (f"192.168.1.{40 + i}", 50000)) for i in range(8)]
    barrier = threading.Barrier(len(devices))

    def attempt(device: TestClient) -> int:
        barrier.wait()
        return _pair(device, code).status_code

    with ThreadPoolExecutor(len(devices)) as pool:
        statuses = list(pool.map(attempt, devices))
    assert sorted(statuses) == [200] + [401] * (len(devices) - 1)
    assert len(_db_rows(app, "SELECT * FROM auth_tokens WHERE scope = 'child'")) == 1


def test_c2_the_claim_itself_is_single_use_without_the_route_lock(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    now: FakeNow,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Below the route's serialization: a second redeem that runs completely between the first
    # one's read and its claim wins, and the first then fails (the claim is a conditional UPDATE).
    code = _code(parent)
    first, second = connect(app.state.db_path), connect(app.state.db_path)

    def always_open(cid: str, sid: str) -> bool:
        return True

    inner: list[object] = []
    original = pairing.parse_time

    def interleave(value: str) -> Any:
        if not inner:
            inner.append("running")
            inner.append(redeem_code(second, code, now=now(), session_is_open=always_open))
        return original(value)

    monkeypatch.setattr(pairing, "parse_time", interleave)
    try:
        outcome = redeem_code(first, code, now=now(), session_is_open=always_open)
    finally:
        first.close()
        second.close()
    assert inner[1] is not None
    assert outcome is None


# --- C3: expiry and ended sessions ----------------------------------------------------------------


def test_c3_a_code_works_just_before_five_minutes(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    code = _code(parent)
    now.advance(seconds=CODE_TTL.total_seconds() - 0.001)
    assert _pair(_device(app), code).status_code == 200


@pytest.mark.parametrize("after", [0.0, 0.001, 60.0, 3600.0])
def test_c3_a_code_is_refused_at_and_after_five_minutes(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow, after: float
) -> None:
    code = _code(parent)
    now.advance(seconds=CODE_TTL.total_seconds() + after)
    assert _err(_pair(_device(app), code)) == (401, "pair_code_invalid")
    assert _db_rows(app, "SELECT * FROM auth_tokens WHERE scope = 'child'") == []


def test_c3_codes_of_an_ended_session_are_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    code = _code(parent)
    append_event(parent, *session, "session_ended")
    assert _err(_pair(_device(app), code)) == (401, "pair_code_invalid")
    # The session-ended hook dropped the session's codes.
    assert _db_rows(app, "SELECT * FROM pairing_codes") == []


def test_c3_redeem_checks_the_session_even_if_the_code_row_survives(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    code = _code(parent)
    conn = connect(app.state.db_path)
    try:
        assert redeem_code(conn, code, now=now(), session_is_open=lambda c, s: False) is None
        row = conn.execute("SELECT used_at FROM pairing_codes WHERE code = ?", (code,)).fetchone()
        assert row["used_at"] is None
    finally:
        conn.close()


def test_c3_the_pair_route_checks_the_session_even_if_the_code_row_survives(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    # A live-looking code row for a session that is not the open one (as if the session-ended
    # hook had not run): the production route refuses it and leaves it unused.
    created = format_time(now())
    expires = format_time(now() + CODE_TTL)
    conn = connect(app.state.db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO pairing_codes "
                "(code, campaign_id, session_id, seat, created_at, expires_at) "
                "VALUES ('4321', ?, 'session-009', 'p1', ?, ?)",
                (session[0], created, expires),
            )
    finally:
        conn.close()
    assert _err(_pair(_device(app), "4321")) == (401, "pair_code_invalid")
    rows = _db_rows(app, "SELECT used_at FROM pairing_codes WHERE code = '4321'")
    assert [row["used_at"] for row in rows] == [None]
    assert _db_rows(app, "SELECT * FROM auth_tokens WHERE scope = 'child'") == []


# --- C4: rate limiting ----------------------------------------------------------------------------


def test_c4_repeated_bad_codes_lock_the_client_out(
    app: FastAPI, parent: TestClient, session: tuple[str, str], mono: FakeMonotonic
) -> None:
    code = _code(parent)
    device = _device(app)
    for _ in range(PAIR_MAX_ATTEMPTS - 1):
        assert _err(_pair(device, _wrong(code))) == (401, "pair_code_invalid")
    locked = _pair(device, _wrong(code))
    assert _err(locked) == (423, "pair_locked")
    assert int(locked.headers["Retry-After"]) == int(PAIR_LOCK_SECONDS)
    # Locked out even with the right code; the code is not used up by the refused attempt.
    assert _err(_pair(device, code)) == (423, "pair_locked")
    # Another device is not affected.
    assert _pair(_device(app, CHILD_B_PEER), code).status_code == 200


def test_c4_the_lockout_ends_after_its_duration(
    app: FastAPI, parent: TestClient, session: tuple[str, str], mono: FakeMonotonic
) -> None:
    code = _code(parent)
    device = _device(app)
    for _ in range(PAIR_MAX_ATTEMPTS):
        _pair(device, _wrong(code))
    mono.advance(PAIR_LOCK_SECONDS - 1)
    assert _err(_pair(device, code)) == (423, "pair_locked")
    mono.advance(1)
    assert _pair(device, code).status_code == 200


@pytest.mark.parametrize(
    "bad", ["", "abcd", "12345", "123", "\uff11\uff12\uff13\uff14", " 1234", "12 4", "-123"]
)
def test_c4_malformed_codes_count_as_wrong_codes(
    app: FastAPI, parent: TestClient, session: tuple[str, str], bad: str
) -> None:
    _code(parent)
    device = _device(app)
    statuses = [_pair(device, bad).status_code for _ in range(PAIR_MAX_ATTEMPTS)]
    assert statuses == [401] * (PAIR_MAX_ATTEMPTS - 1) + [423]


@pytest.mark.parametrize(
    "body", [{"code": "1" * 17}, {"code": 1234}, {"code": None}, {}, {"code": "1234", "x": 1}]
)
def test_c4_bad_pair_bodies_are_422(
    parent: TestClient, session: tuple[str, str], app: FastAPI, body: dict[str, Any]
) -> None:
    assert _err(_device(app).post(PAIR, json=body)) == (422, "invalid_request")


def test_c4_simultaneous_wrong_codes_from_one_peer_stay_within_the_budget(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code = _code(parent)
    lookups: list[str] = []
    real = auth_api.redeem_code

    def spy(*args: Any, **kwargs: Any) -> Any:
        lookups.append("x")
        return real(*args, **kwargs)

    monkeypatch.setattr(auth_api, "redeem_code", spy)
    device = _device(app)
    burst = 24
    barrier = threading.Barrier(burst)

    def attempt(_: int) -> int:
        barrier.wait()
        return _pair(device, _wrong(code)).status_code

    with ThreadPoolExecutor(burst) as pool:
        statuses = list(pool.map(attempt, range(burst)))
    assert len(lookups) == PAIR_MAX_ATTEMPTS
    assert statuses.count(401) == PAIR_MAX_ATTEMPTS - 1
    assert statuses.count(423) == burst - (PAIR_MAX_ATTEMPTS - 1)


def test_c4_one_peer_cannot_search_the_code_space_within_a_codes_life(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    mono: FakeMonotonic,
    now: FakeNow,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code = _code(parent)
    lookups: list[str] = []
    real = auth_api.redeem_code

    def spy(conn: Any, guess: str, **kwargs: Any) -> Any:
        lookups.append(guess)
        return real(conn, guess, **kwargs)

    monkeypatch.setattr(auth_api, "redeem_code", spy)
    device = _device(app)
    # One guess a second for the code's whole life.
    for second in range(int(CODE_TTL.total_seconds())):
        guess = f"{second:04d}" if f"{second:04d}" != code else "9999"
        _pair(device, guess)
        mono.advance(1)
        now.advance(seconds=1)
    assert len(lookups) <= PAIR_MAX_ATTEMPTS
    assert len(lookups) / pairing.CODE_SPACE < 0.001


def test_c4_a_global_cap_stops_many_peers(
    app: FastAPI, parent: TestClient, session: tuple[str, str], mono: FakeMonotonic
) -> None:
    # With the default limits the cancellation (C27) fires on the same wrong code; switch it off
    # here so the per-minute cap is proven on its own.
    app.state.pair_limiter = PairRateLimiter(clock=mono, cancel_after_failures=10**6)
    code = _code(parent)
    for i in range(GLOBAL_MAX_FAILURES_PER_MINUTE):
        peer = _device(app, (f"10.0.{i // 200}.{i % 200 + 1}", 50000))
        assert _pair(peer, _wrong(code)).status_code == 401
    fresh = _device(app, ("10.9.9.9", 50000))
    refused = _pair(fresh, code)
    assert _err(refused) == (429, "pair_rate_limited")
    assert int(refused.headers["Retry-After"]) >= 1
    mono.advance(GLOBAL_WINDOW_SECONDS)
    assert _pair(fresh, code).status_code == 200


def test_c4_simultaneous_wrong_codes_from_many_peers_stay_within_the_global_cap(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    mono: FakeMonotonic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.state.pair_limiter = PairRateLimiter(clock=mono, cancel_after_failures=10**6)
    code = _code(parent)
    lookups: list[str] = []
    real = auth_api.redeem_code

    def spy(*args: Any, **kwargs: Any) -> Any:
        lookups.append("x")
        return real(*args, **kwargs)

    monkeypatch.setattr(auth_api, "redeem_code", spy)
    burst = GLOBAL_MAX_FAILURES_PER_MINUTE + 15
    devices = [_device(app, (f"10.1.0.{i + 1}", 50000)) for i in range(burst)]
    barrier = threading.Barrier(burst)

    def attempt(device: TestClient) -> int:
        barrier.wait()
        return _pair(device, _wrong(code)).status_code

    with ThreadPoolExecutor(burst) as pool:
        statuses = list(pool.map(attempt, devices))
    assert len(lookups) == GLOBAL_MAX_FAILURES_PER_MINUTE
    assert statuses.count(429) == burst - GLOBAL_MAX_FAILURES_PER_MINUTE


# --- C27: repeated wrong codes cancel the live codes ----------------------------------------------


def _peer(i: int) -> tuple[str, int]:
    return (f"10.2.{i // 200}.{i % 200 + 1}", 50000)


def _live_codes(app: FastAPI) -> list[str]:
    rows = _db_rows(app, "SELECT code FROM pairing_codes WHERE used_at IS NULL ORDER BY code")
    return [row["code"] for row in rows]


def _notices_socket(parent: TestClient, app: FastAPI) -> Any:
    port = app.state.settings.port
    headers = {"host": f"127.0.0.1:{port}", "origin": f"http://127.0.0.1:{port}"}
    return parent.websocket_connect("/ws", headers=headers)


def test_c27_wrong_codes_from_many_peers_cancel_every_live_code(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    p1 = _code(parent, "p1")
    p2 = _code(parent, "p2")
    with _notices_socket(parent, app) as ws:
        ws.send_json({"type": "auth", "token": parent.headers[TOKEN_HEADER]})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "subscribe", "topics": ["notices"]})
        assert ws.receive_json()["topics"] == ["notices"]
        # Four devices, five wrong codes each (each device locks itself out on its fifth).
        wrong = [c for c in (f"{n:04d}" for n in range(100)) if c not in (p1, p2)]
        for i in range(CANCEL_AFTER_FAILURES - 1):
            _pair(_device(app, _peer(i // PAIR_MAX_ATTEMPTS)), wrong[i])
        assert _live_codes(app) == sorted([p1, p2])  # one short of the threshold: nothing yet
        _pair(_device(app, _peer(3)), wrong[CANCEL_AFTER_FAILURES - 1])
        assert _live_codes(app) == []
        notice = ws.receive_json()
        assert notice["topic"] == "notices"
        assert notice["payload"]["level"] == "warn"
        assert notice["payload"]["source"] == "pairing"
        assert "cancelled" in notice["payload"]["message"]
        assert "wrong" in notice["payload"]["message"]
    # Refused with a stable code, even for a fresh device holding a once-right code.
    fresh = _device(app, ("10.9.9.9", 50000))
    assert _err(_pair(fresh, p1)) == (409, "pair_codes_cancelled")
    assert _err(_pair(fresh, "0000")) == (409, "pair_codes_cancelled")
    assert _db_rows(app, "SELECT * FROM auth_tokens WHERE scope = 'child'") == []
    # The parent issues a new code: pairing works again at once.
    new_code = _code(parent, "p1")
    assert _pair(fresh, new_code).status_code == 200


def test_c27_one_short_of_the_threshold_or_spread_over_more_than_a_codes_life_cancels_nothing(
    app: FastAPI, parent: TestClient, session: tuple[str, str], mono: FakeMonotonic
) -> None:
    code = _code(parent)
    for i in range(CANCEL_AFTER_FAILURES - 1):
        assert _pair(_device(app, _peer(i)), _wrong(code)).status_code == 401
    assert _live_codes(app) == [code]
    # The old failures leave the window (one code's life) before the next one arrives.
    mono.advance(CANCEL_WINDOW_SECONDS)
    assert _pair(_device(app, _peer(500)), _wrong(code)).status_code == 401
    assert _live_codes(app) == [code]
    assert not app.state.pair_limiter.codes_cancelled
    assert _pair(_device(app, ("10.9.9.9", 50000)), code).status_code == 200


def _wrong_codes(n: int, *live: str) -> list[str]:
    return [c for c in (f"{i:04d}" for i in range(n + len(live) + 5)) if c not in live][:n]


def test_c33_reissuing_a_seat_while_other_codes_are_live_keeps_the_wrong_code_count(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    p1 = _code(parent, "p1")
    p2 = _code(parent, "p2")
    wrong = _wrong_codes(CANCEL_AFTER_FAILURES + 5, p1, p2)
    for i in range(CANCEL_AFTER_FAILURES - 1):
        assert _pair(_device(app, _peer(i)), wrong[i]).status_code == 401
    # Re-issuing p2 while p1 is still live does not hand the guessers a fresh budget.
    p2 = _code(parent, "p2")
    assert p1 in _live_codes(app)
    last = next(c for c in wrong[CANCEL_AFTER_FAILURES - 1 :] if c not in (p1, p2))
    assert _pair(_device(app, _peer(100)), last).status_code == 401
    assert _live_codes(app) == []
    assert app.state.pair_limiter.codes_cancelled
    assert _err(_pair(_device(app, _peer(101)), p1)) == (409, "pair_codes_cancelled")


def test_c33_issuing_when_no_other_code_is_live_resets_the_wrong_code_count(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    old = _code(parent, "p1")
    wrong = _wrong_codes(CANCEL_AFTER_FAILURES + 5, old)
    for i in range(CANCEL_AFTER_FAILURES - 1):
        assert _pair(_device(app, _peer(i)), wrong[i]).status_code == 401
    # Re-issuing the only live code drops it: no earlier code is left, so the count resets.
    new = _code(parent, "p1")
    assert _live_codes(app) == [new]
    for i, code in enumerate(c for c in wrong if c != new):
        if i == CANCEL_AFTER_FAILURES - 1:
            break
        assert _pair(_device(app, _peer(200 + i)), code).status_code == 401
    assert _live_codes(app) == [new]
    assert not app.state.pair_limiter.codes_cancelled
    assert _pair(_device(app, _peer(300)), new).status_code == 200


def test_c27_simultaneous_wrong_codes_from_many_peers_stop_at_the_threshold(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code = _code(parent)
    lookups: list[str] = []
    real = auth_api.redeem_code

    def spy(*args: Any, **kwargs: Any) -> Any:
        lookups.append("x")
        return real(*args, **kwargs)

    monkeypatch.setattr(auth_api, "redeem_code", spy)
    burst = CANCEL_AFTER_FAILURES + 15
    devices = [_device(app, _peer(i)) for i in range(burst)]
    barrier = threading.Barrier(burst)

    def attempt(device: TestClient) -> int:
        barrier.wait()
        return _pair(device, _wrong(code)).status_code

    with ThreadPoolExecutor(burst) as pool:
        statuses = list(pool.map(attempt, devices))
    assert len(lookups) == CANCEL_AFTER_FAILURES
    assert statuses.count(409) == burst - CANCEL_AFTER_FAILURES
    assert _live_codes(app) == []


def test_c27_the_guessing_budget_per_pairing_round() -> None:
    # Fewer than CANCEL_AFTER_FAILURES wrong guesses per round, however many devices guess: under
    # 0.2% against one live code, under 2% against all 9 seats (p1..p8, party) live at once.
    assert CANCEL_AFTER_FAILURES / pairing.CODE_SPACE <= 0.002
    assert CANCEL_AFTER_FAILURES * 9 / pairing.CODE_SPACE < 0.02
    assert CODE_TTL.total_seconds() == CANCEL_WINDOW_SECONDS


# --- C5: the child token --------------------------------------------------------------------------


def test_c5_a_successful_pair_returns_a_child_token_bound_to_session_and_seat(
    app: FastAPI, parent: TestClient, party_session: tuple[str, str], now: FakeNow
) -> None:
    session = party_session
    response = _pair(_device(app), _code(parent, "party"))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"token", "seat"}
    assert body["seat"] == "party"
    token = body["token"]
    assert TOKEN_RE.fullmatch(token)
    rows = _db_rows(app, "SELECT * FROM auth_tokens WHERE scope = 'child'")
    assert len(rows) == 1
    row = rows[0]
    assert row["token_hash"] == hashlib.sha256(token.encode()).hexdigest()
    assert (row["campaign_id"], row["session_id"], row["seat"]) == (*session, "party")
    assert row["expires_at"] == (now() + DEFAULT_TOKEN_TTL).isoformat().replace("+00:00", "Z")
    assert row["revoked_at"] is None
    # The plaintext is stored nowhere in the database.
    conn = connect(app.state.db_path)
    try:
        dump = "\n".join(conn.iterdump())
    finally:
        conn.close()
    assert token not in dump
    # The token opens a child route.
    probe = _device(app).get(CHILD_PROBE, headers={TOKEN_HEADER: token})
    assert probe.json() == {"seat": "party", "session_id": session[1]}


# --- C6: scopes -----------------------------------------------------------------------------------


def _parent_routes(app: FastAPI) -> list[tuple[str, str]]:
    out = []
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if not isinstance(route, APIRoute) or context.path is None:
            continue
        if not context.path.startswith("/api") or context.path == CHILD_PROBE:
            continue
        # The child routes take a child token (tests/test_child_view.py refuses parents there).
        if context.path.startswith((CHILD_ROUTE_PREFIX, FILES_ROUTE_PREFIX)):
            continue
        for method in sorted(context.methods or ()):
            if (method, context.path) not in NO_TOKEN_ROUTES:
                out.append((method, context.path))
    return out


def test_c6_a_child_token_is_refused_on_every_parent_route(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    child_token = _pair(_device(app), _code(parent)).json()["token"]
    routes = _parent_routes(app)
    # Not vacuous: the known parent routes are in the enumerated set.
    assert ("POST", PAIRING_CODES) in routes
    assert ("GET", "/api/sessions/current") in routes
    assert ("GET", "/api/campaigns") in routes
    device = _device(app)
    for method, path in routes:
        filled = re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: session[0], path)
        response = device.request(method, filled, headers={TOKEN_HEADER: child_token}, json={})
        assert _err(response) == (403, "auth_scope_forbidden"), (method, path)


def test_c6_a_parent_token_is_refused_where_a_child_token_is_required(
    parent: TestClient, session: tuple[str, str]
) -> None:
    assert _err(parent.get(CHILD_PROBE)) == (403, "auth_scope_forbidden")


# --- C7: dead child tokens on HTTP (the WebSocket side is in test_ws.py) --------------------------


def test_c7_a_child_token_of_an_ended_session_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    token = _pair(_device(app), _code(parent)).json()["token"]
    device = _device(app)
    assert device.get(CHILD_PROBE, headers={TOKEN_HEADER: token}).status_code == 200
    append_event(parent, *session, "session_ended")
    assert _err(device.get(CHILD_PROBE, headers={TOKEN_HEADER: token})) == (401, "auth_invalid")
    # The session-ended hook also revoked it in the database.
    row = _db_rows(app, "SELECT revoked_at FROM auth_tokens WHERE scope = 'child'")[0]
    assert row["revoked_at"] is not None


def test_c7_a_child_token_of_a_session_that_is_not_open_is_refused_even_unrevoked(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    # A token bound to another (not open) session: refused by the session check alone.
    conn = connect(app.state.db_path)
    try:
        stray = issue_token(
            conn,
            TokenScope.child,
            campaign_id=session[0],
            session_id="session-002",
            seat="p1",
            now=now(),
        ).token
        unbound = issue_token(conn, TokenScope.child, now=now()).token
    finally:
        conn.close()
    device = _device(app)
    for token in (stray, unbound):
        assert _err(device.get(CHILD_PROBE, headers={TOKEN_HEADER: token})) == (
            401,
            "auth_invalid",
        )


def test_c7_revoked_and_expired_child_tokens_are_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    device = _device(app)
    revoked = _pair(device, _code(parent, "p1")).json()["token"]
    expiring = _pair(device, _code(parent, "p2")).json()["token"]
    conn = connect(app.state.db_path)
    try:
        assert revoke_token(conn, hash_token(revoked), now=now())
    finally:
        conn.close()
    assert _err(device.get(CHILD_PROBE, headers={TOKEN_HEADER: revoked})) == (401, "auth_invalid")
    now.advance(seconds=DEFAULT_TOKEN_TTL.total_seconds() - 1)
    assert device.get(CHILD_PROBE, headers={TOKEN_HEADER: expiring}).status_code == 200
    now.advance(seconds=1)
    assert _err(device.get(CHILD_PROBE, headers={TOKEN_HEADER: expiring})) == (401, "auth_invalid")


# --- C8: generation and logging -------------------------------------------------------------------


def test_c8_codes_come_from_the_secrets_csprng(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def randbelow(n: int) -> int:
        calls.append(n)
        return 42

    monkeypatch.setattr(pairing.secrets, "randbelow", randbelow)
    assert generate_code() == "0042"
    assert calls == [10_000]


def test_c8_codes_are_four_digits_and_spread_over_the_space() -> None:
    codes = {generate_code() for _ in range(2000)}
    assert all(CODE_SHAPE.fullmatch(c) for c in codes)
    assert len(codes) > 1500  # 2000 draws from 10,000 values: ~1,800 distinct expected


def test_c8_a_colliding_draw_is_drawn_again(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    conn = connect(app.state.db_path)
    try:
        cid, sid = session
        draws = iter(["5555", "5555", "5555", "6666"])
        first = issue_code(conn, campaign_id=cid, session_id=sid, seat="p1", now=now())
        assert first.code != "" and CODE_SHAPE.fullmatch(first.code)
        live = issue_code(
            conn, campaign_id=cid, session_id=sid, seat="p2", now=now(), generate=lambda: "5555"
        )
        assert live.code == "5555"
        nxt = issue_code(
            conn,
            campaign_id=cid,
            session_id=sid,
            seat="p3",
            now=now(),
            generate=lambda: next(draws),
        )
        assert nxt.code == "6666"
        live_codes = [r["code"] for r in conn.execute("SELECT code FROM pairing_codes")]
        assert sorted(live_codes) == sorted({first.code, "5555", "6666"})
        # A dead (expired) row never blocks a draw.
        later = now() + CODE_TTL
        again = issue_code(
            conn, campaign_id=cid, session_id=sid, seat="p4", now=later, generate=lambda: "5555"
        )
        assert again.code == "5555"
    finally:
        conn.close()


def test_c8_a_full_code_space_is_reported_not_looped_forever(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    conn = connect(app.state.db_path)
    try:
        cid, sid = session
        issue_code(
            conn, campaign_id=cid, session_id=sid, seat="p1", now=now(), generate=lambda: "7777"
        )
        with pytest.raises(CodeSpaceExhaustedError):
            issue_code(
                conn, campaign_id=cid, session_id=sid, seat="p2", now=now(), generate=lambda: "7777"
            )
    finally:
        conn.close()


def test_c8_codes_are_never_logged(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(pairing, "generate_code", lambda: "8642")
    code = _code(parent, "p1")
    assert code == "8642"
    device = _device(app)
    _pair(device, "8643")
    _pair(device, "8642")
    _pair(device, "8642")
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "pairing code issued" in text  # the logs are captured (not vacuous)
    assert "8642" not in text
    assert "8643" not in text


def test_c8_code_ttl_and_attempt_budget_are_the_plan_values() -> None:
    assert (timedelta(minutes=5), 4, 5) == (CODE_TTL, pairing.CODE_DIGITS, PAIR_MAX_ATTEMPTS)
