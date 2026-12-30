"""The approval gate on ``GET /api/files/{cid}/{sid}/{image_id}``, through the FastAPI app.

A parent token gets any stored picture; a child token gets only its own session's approved main
picture; everything else is 403 ``not_approved`` for a child, decided before the file system is
looked at. Real HTTP with real paired child tokens and the fake picture provider.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dnd.config import Settings
from dnd.core.auth import TOKEN_HEADER, TokenScope, issue_token
from dnd.core.pairing import PairRateLimiter
from dnd.db import connect
from helpers import (
    EIGHT_PLAYERS,
    PARTY_OPTIONS,
    FakeMonotonic,
    FakeNow,
    append_event,
    local_client,
    make_app,
    open_session,
    pair_child,
)

LOOPBACK = ("127.0.0.1", 50000)
CHILD_A_PEER = ("192.168.1.30", 50000)
CHILD_B_PEER = ("192.168.1.31", 50000)


@pytest.fixture
def now() -> FakeNow:
    return FakeNow()


@pytest.fixture
def app(settings: Settings, fake_clock: Callable[[], str], now: FakeNow) -> FastAPI:
    application = make_app(settings, fake_clock, auth_now=now)
    application.state.pair_limiter = PairRateLimiter(clock=FakeMonotonic())
    return application


@pytest.fixture
def parent(app: FastAPI, now: FakeNow) -> Iterator[TestClient]:
    with local_client(app, client=LOOPBACK) as test_client:
        conn = connect(app.state.db_path)
        try:
            test_client.headers[TOKEN_HEADER] = issue_token(
                conn, TokenScope.parent, now=now()
            ).token
        finally:
            conn.close()
        yield test_client


def _play(parent: TestClient, name: str = "Adventure 1", **kwargs: Any) -> tuple[str, str]:
    cid, sid = open_session(parent, name, players=EIGHT_PLAYERS[:2], **kwargs)
    assert parent.post(f"/api/sessions/{sid}/start").status_code == 200
    return cid, sid


@pytest.fixture
def session(parent: TestClient) -> tuple[str, str]:
    return _play(parent)


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}, body
    return response.status_code, body["error"]["code"]


def _make(parent: TestClient, app: FastAPI, sid: str) -> str:
    assert parent.post(f"/api/sessions/{sid}/images/request").status_code == 202
    assert parent.portal is not None
    parent.portal.call(app.state.image_jobs.wait_idle)
    pending = parent.get("/api/sessions/current").json()["state"]["pending_images"]
    image_id: str = pending[-1]["image_id"]
    return image_id


def _device(app: FastAPI, token: str, peer: tuple[str, int] = CHILD_A_PEER) -> TestClient:
    client = local_client(app, client=peer)
    client.headers[TOKEN_HEADER] = token
    return client


def _url(cid: str, sid: str, image_id: str) -> str:
    return f"/api/files/{cid}/{sid}/{image_id}"


def test_c9_a_pending_picture_is_refused_to_a_child_until_approved_then_served(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    child = _device(app, pair_child(app, parent, "p1", CHILD_A_PEER))
    image_id = _make(parent, app, sid)
    url = _url(cid, sid, image_id)
    assert _err(child.get(url)) == (403, "not_approved")
    # The parent sees the pending picture to decide on it.
    served = parent.get(url)
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/jpeg"
    assert served.headers["cache-control"] == "no-store"
    assert served.content[:3] == b"\xff\xd8\xff"
    assert parent.post(f"/api/sessions/{sid}/images/{image_id}/approve").status_code == 200
    approved = child.get(url)
    assert approved.status_code == 200
    assert approved.content == served.content
    assert approved.headers["cache-control"] == "no-store"
    assert approved.headers["x-content-type-options"] == "nosniff"


def test_c9_every_seat_and_the_party_screen_get_the_main_picture(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    a = _device(app, pair_child(app, parent, "p1", CHILD_A_PEER))
    b = _device(app, pair_child(app, parent, "p2", CHILD_B_PEER), CHILD_B_PEER)
    image_id = _make(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{image_id}/approve").status_code == 200
    for device in (a, b):
        assert device.get(_url(cid, sid, image_id)).status_code == 200


def test_c9_a_party_screen_follows_the_same_gate(app: FastAPI, parent: TestClient) -> None:
    cid, sid = _play(parent, options=PARTY_OPTIONS)
    party = _device(app, pair_child(app, parent, "party", CHILD_A_PEER))
    image_id = _make(parent, app, sid)
    assert _err(party.get(_url(cid, sid, image_id))) == (403, "not_approved")
    assert parent.post(f"/api/sessions/{sid}/images/{image_id}/approve").status_code == 200
    assert party.get(_url(cid, sid, image_id)).status_code == 200


def test_c9_rejected_and_replaced_pictures_are_refused_to_a_child(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    child = _device(app, pair_child(app, parent, "p1", CHILD_A_PEER))
    first = _make(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{first}/approve").status_code == 200
    second = _make(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{second}/approve").status_code == 200
    # The older approved picture is no longer the one shown: refused, though the file exists.
    assert _err(child.get(_url(cid, sid, first))) == (403, "not_approved")
    assert parent.get(_url(cid, sid, first)).status_code == 200
    assert child.get(_url(cid, sid, second)).status_code == 200
    third = _make(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{third}/reject").status_code == 200
    assert _err(child.get(_url(cid, sid, third))) == (403, "not_approved")
    # The rejected file is gone: the parent gets 404.
    assert _err(parent.get(_url(cid, sid, third))) == (404, "image_not_found")


def test_c9_another_sessions_picture_is_refused_to_a_child(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    old = _make(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{old}/approve").status_code == 200
    append_event(parent, cid, sid, "session_ended", {})
    cid2, sid2 = _play(parent, "Adventure 2")
    child = _device(app, pair_child(app, parent, "p1", CHILD_A_PEER))
    # The old session's main picture belongs to another session: refused to this child.
    assert _err(child.get(_url(cid, sid, old))) == (403, "not_approved")
    # The same picture id under this child's own session ids: no such approved picture.
    assert _err(child.get(_url(cid2, sid2, old))) == (403, "not_approved")
    # The parent may still open the ended session's picture.
    assert parent.get(_url(cid, sid, old)).status_code == 200


def test_c9_a_child_is_refused_before_any_file_lookup(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    child = _device(app, pair_child(app, parent, "p1", CHILD_A_PEER))
    missing = "img-0123456789ab.jpg"
    # A missing file is 403 to a child (no existence leak) and 404 to the parent.
    assert _err(child.get(_url(cid, sid, missing))) == (403, "not_approved")
    assert _err(parent.get(_url(cid, sid, missing))) == (404, "image_not_found")


def test_c9_a_missing_approved_file_is_404_to_the_child(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    child = _device(app, pair_child(app, parent, "p1", CHILD_A_PEER))
    image_id = _make(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{image_id}/approve").status_code == 200
    (app.state.engine.paths.images_dir(cid, sid) / image_id).unlink()
    assert _err(child.get(_url(cid, sid, image_id))) == (404, "image_not_found")


@pytest.mark.parametrize(
    "path",
    [
        "/api/files/adventure-1/session-001/img-XYZXYZXYZXYZ.jpg",
        "/api/files/adventure-1/session-001/img-0123456789ab.png",
        "/api/files/adventure-1/session-001/IMG-0123456789AB.JPG",
        "/api/files/adventure-1/session-001/CON",
        "/api/files/adventure-1/session-001/..%5C..%5Capp.db",
        "/api/files/adventure-1/session-000/img-0123456789ab.jpg",
        "/api/files/adventure-1/session-1/img-0123456789ab.jpg",
        "/api/files/Adventure-1/session-001/img-0123456789ab.jpg",
        "/api/files/nul/session-001/img-0123456789ab.jpg",
        "/api/files/a..b/session-001/img-0123456789ab.jpg",
    ],
)
def test_c9_ids_are_validated_before_any_file_access(
    app: FastAPI, parent: TestClient, session: tuple[str, str], path: str
) -> None:
    assert _err(parent.get(path)) == (400, "invalid_id")


def test_c9_path_tricks_never_reach_a_file(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    for path in (
        "/api/files/adventure-1/session-001/../../app.db",
        "/api/files/adventure-1/../../app.db",
        "/api/files/adventure-1/session-001/images/img-0123456789ab.jpg",
    ):
        response = parent.get(path)
        assert response.status_code in (400, 404), (path, response.status_code)
        assert response.headers["content-type"].startswith("application/json")


def test_c9_no_token_or_a_bad_token_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    image_id = _make(parent, app, sid)
    anon = local_client(app, client=CHILD_A_PEER)
    assert _err(anon.get(_url(cid, sid, image_id))) == (401, "auth_required")
    assert _err(anon.get(_url(cid, sid, image_id), headers={TOKEN_HEADER: "A" * 43})) == (
        401,
        "auth_invalid",
    )
    # A token in the URL is ignored.
    token = parent.headers[TOKEN_HEADER]
    assert _err(anon.get(_url(cid, sid, image_id) + f"?token={token}")) == (401, "auth_required")


def test_c9_a_child_token_of_an_ended_session_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    child = _device(app, pair_child(app, parent, "p1", CHILD_A_PEER))
    image_id = _make(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{image_id}/approve").status_code == 200
    assert child.get(_url(cid, sid, image_id)).status_code == 200
    append_event(parent, cid, sid, "session_ended", {})
    assert child.get(_url(cid, sid, image_id)).status_code == 401
