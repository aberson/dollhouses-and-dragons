"""The child view through the FastAPI app: shape, seats, the approval gate and who may read it.

Test names carry the id of the coverage case they prove (C5..C8). Every call is real HTTP through
the app, with child tokens from real pairing, against a temporary data directory.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

from dnd.config import Settings
from dnd.core.auth import TOKEN_HEADER, TokenScope, issue_token
from dnd.core.pairing import PairRateLimiter
from dnd.db import connect
from dnd.game.events import EVENT_TYPES
from dnd.game.views import CHILD_SEAT_KEYS, CHILD_VIEW_KEYS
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
VIEW = "/api/child/view"
IMG_SCENE = "img-0123456789ab.jpg"
IMG_AVATAR = "img-abcdef012345.jpg"

# Event types that may feed the child view: parent-entered data and approvals.
CHILD_SOURCES = frozenset(
    {
        "session_started",
        "player_added",
        "character_set",
        "avatar_approved",
        "scene_set",
        "action_set_shown",
        "action_picked",
        "action_resolved",
        "action_reopened",
        "encounter_started",
        "turn_advanced",
        "encounter_ended",
        "image_approved",
        "shelf_image_shown",
        "session_ended",
    }
)

# One planted event of every other type, full of marker text that must never reach a child.
SECRET = "SECRET"
PLANTED: dict[str, list[dict[str, Any]]] = {
    "activity_set": [{"title": f"{SECRET}-activity", "detail": f"{SECRET}-detail"}],
    "npc_added": [{"name": f"{SECRET}-npc", "detail": f"{SECRET}-npc-detail"}],
    "enemy_added": [{"name": f"{SECRET}-enemy", "detail": f"{SECRET}-enemy-detail"}],
    "npc_removed": [{"name": f"{SECRET}-npc"}],
    "enemy_removed": [{"name": f"{SECRET}-enemy"}],
    "suggestion_offered": [
        {
            "suggestion": {
                "kind": "character",
                "title": f"{SECRET}-name",
                "detail": "",
                "seat": "p1",
            }
        },
        {"suggestion": {"kind": "scene", "title": f"{SECRET}-scene", "detail": f"{SECRET}-d"}},
        {
            "suggestion": {
                "kind": "action_set",
                "title": f"{SECRET}-act",
                "detail": "",
                "choices": [f"{SECRET}-1", f"{SECRET}-2"],
            }
        },
    ],
    "suggestion_dismissed": [{"suggestion_id": "sug-1"}],
    "suggestion_approved": [{"suggestion_id": "sug-2"}],
    "image_requested": [
        {"job_id": "job-90", "purpose": "avatar", "seat": "p1", "prompt": f"{SECRET}-prompt"},
        {"job_id": "job-91", "purpose": "scene", "prompt": f"{SECRET}-prompt"},
    ],
    "image_ready": [
        {"job_id": "job-90", "image_id": IMG_AVATAR},
        {"job_id": "job-91", "image_id": IMG_SCENE},
    ],
    "image_failed": [{"job_id": "job-99", "reason": f"{SECRET}-reason"}],
    "image_rejected": [{"image_id": "img-ffffffffffff.jpg"}],
    "steer_note": [{"text": f"{SECRET}-steer"}],
}


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}, body
    return response.status_code, body["error"]["code"]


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
        test_client.headers[TOKEN_HEADER] = _issue(app, now, TokenScope.parent)
        yield test_client


def _issue(app: FastAPI, now: FakeNow, scope: TokenScope, **bound: str) -> str:
    conn = connect(app.state.db_path)
    try:
        return issue_token(conn, scope, now=now(), **bound).token  # type: ignore[arg-type]
    finally:
        conn.close()


@pytest.fixture
def session(parent: TestClient) -> tuple[str, str]:
    """A per-child session with two players: p1 (Child A) and p2 (Child B)."""
    return open_session(parent, players=EIGHT_PLAYERS[:2])


def _view(app: FastAPI, token: str, peer: tuple[str, int] = CHILD_A_PEER) -> dict[str, Any]:
    response = local_client(app, client=peer).get(VIEW, headers={TOKEN_HEADER: token})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _get(app: FastAPI, token: str) -> Any:
    return local_client(app, client=CHILD_A_PEER).get(VIEW, headers={TOKEN_HEADER: token})


def _without_version(view: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in view.items() if k != "version"}


def _set_character(parent: TestClient, sid: str, seat: str, name: str) -> None:
    response = parent.post(
        f"/api/sessions/{sid}/players/{seat}/character", json={"character_name": name}
    )
    assert response.status_code == 200, response.text


# --- C5 and the Done-when integration test --------------------------------------------------------


def test_c5_integration_two_players_two_tokens_each_sees_only_its_own_seat(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    _cid, sid = session
    _set_character(parent, sid, "p1", "Captain Pebble")
    _set_character(parent, sid, "p2", "Lady Fizz")
    token_a = pair_child(app, parent, "p1", CHILD_A_PEER)
    token_b = pair_child(app, parent, "p2", CHILD_B_PEER)
    view_a = _view(app, token_a, CHILD_A_PEER)
    view_b = _view(app, token_b, CHILD_B_PEER)
    assert view_a["me"] == {"seat": "p1", "name": "Captain Pebble", "avatar_url": None}
    assert view_b["me"] == {"seat": "p2", "name": "Lady Fizz", "avatar_url": None}
    for view in (view_a, view_b):
        assert view["party"] == []
        assert view["view_mode"] == "per-child"
        assert view["status"] == "lobby"
        # Nothing of the other seat anywhere in the body.
    assert "Lady Fizz" not in json.dumps(view_a)
    assert "Captain Pebble" not in json.dumps(view_b)
    assert "p2" not in json.dumps(view_a)


def test_c5_the_view_has_exactly_the_section_6_shape(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    view = _view(app, pair_child(app, parent, "p1"))
    assert tuple(view) == CHILD_VIEW_KEYS
    assert CHILD_VIEW_KEYS == (
        "status",
        "version",
        "view_mode",
        "me",
        "party",
        "scene_title",
        "main_image_url",
        "action_set",
        "turn",
    )
    assert tuple(view["me"]) == CHILD_SEAT_KEYS == ("seat", "name", "avatar_url")
    # Fields later steps fill are present with their empty values.
    assert view["main_image_url"] is None
    assert view["action_set"] is None
    assert view["turn"] is None
    assert view["me"]["avatar_url"] is None
    assert view["scene_title"] == ""
    # Before a character is set the seat has no name (the parent's label is not shown).
    assert view["me"]["name"] is None
    assert "Child A" not in json.dumps(view)
    assert view["version"] == 2


def test_c5_the_party_token_sees_every_seat_and_no_me(app: FastAPI, parent: TestClient) -> None:
    options = {**PARTY_OPTIONS, "players": 3}
    _cid, sid = open_session(parent, options=options, players=EIGHT_PLAYERS[:2])
    _set_character(parent, sid, "p1", "Captain Pebble")
    token = pair_child(app, parent, "party")
    view = _view(app, token)
    assert tuple(view) == CHILD_VIEW_KEYS
    assert view["view_mode"] == "party"
    assert view["me"] is None
    assert view["party"] == [
        {"seat": "p1", "name": "Captain Pebble", "avatar_url": None},
        {"seat": "p2", "name": None, "avatar_url": None},
    ]
    # A player added later appears on the shared screen.
    parent.post(f"/api/sessions/{sid}/players", json={"label": "Child C"})
    assert [s["seat"] for s in _view(app, token)["party"]] == ["p1", "p2", "p3"]


def test_party_mirror_matches_only_the_shared_device(app, parent):
    open_session(parent, options=PARTY_OPTIONS, players=("Child A", "Child B"))
    child = pair_child(app, parent, "party")
    mirrors = parent.get("/api/sessions/current").json()["child_views"]
    assert set(mirrors) == {"party"}
    assert mirrors["party"] == _view(app, child)


def test_parent_mirrors_match_the_paired_tablets_and_hide_unapproved_data(app, parent, session):
    cid, sid = session
    base = f"/api/sessions/{sid}"
    first = pair_child(app, parent, "p1", CHILD_A_PEER)
    second = pair_child(app, parent, "p2", CHILD_B_PEER)
    _set_character(parent, sid, "p1", "Zulven")
    parent.post(base + "/start").raise_for_status()
    append_event(parent, cid, sid, "scene_set", {"title": "Mavora"})
    for job, image in [("job-1", "img-0123456789ab.jpg"), ("job-2", "img-abcdef012345.jpg")]:
        append_event(parent, cid, sid, "image_requested", {"job_id": job, "purpose": "scene"})
        append_event(parent, cid, sid, "image_ready", {"job_id": job, "image_id": image})
    append_event(parent, cid, sid, "image_approved", {"image_id": "img-0123456789ab.jpg"})
    append_event(
        parent, cid, sid, "suggestion_offered", {"suggestion": {"kind": "scene", "title": "Volnix"}}
    )
    append_event(parent, cid, sid, "encounter_started", {"order": [{"kind": "seat", "id": "p1"}]})
    shown = parent.post(
        base + "/action-sets",
        json={"prompt": "Which?", "choices": ["Up", "Down"], "for_seat": "p1"},
    )
    shown.raise_for_status()
    current = _view(app, first)["action_set"]["id"]
    parent.post(
        "/api/child/pick",
        json={"action_set_id": current, "choice_index": 1},
        headers={TOKEN_HEADER: first},
    ).raise_for_status()
    mirrors = parent.get("/api/sessions/current").json()["child_views"]
    assert set(mirrors) == {"p1", "p2"}
    assert mirrors["p1"] == _view(app, first)
    assert mirrors["p2"] == _view(app, second)
    assert mirrors["p1"]["action_set"]["my_pick"] == 1
    assert mirrors["p2"]["action_set"] is None
    assert mirrors["p1"]["turn"] == {"mine": True, "current_name": "Zulven"}
    assert mirrors["p1"]["scene_title"] == "Mavora"
    assert mirrors["p1"]["main_image_url"] == f"/api/files/{cid}/{sid}/img-0123456789ab.jpg"
    assert "Volnix" not in json.dumps(mirrors)
    assert "img-abcdef012345.jpg" not in json.dumps(mirrors)
    assert parent.get("/api/sessions/current", headers={TOKEN_HEADER: first}).status_code == 403
    assert "child_views" not in _view(app, first)


def test_c5_status_follows_the_session(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    token = pair_child(app, parent, "p1")
    assert _view(app, token)["status"] == "lobby"
    parent.post(f"/api/sessions/{session[1]}/start")
    assert _view(app, token)["status"] == "playing"


# --- C6: only approval events and parent-entered data reach the child view ------------------------


def test_c6_every_non_source_event_type_is_planted_by_this_test() -> None:
    # A new event type must be classified here: a child source, or planted below.
    assert set(PLANTED) | CHILD_SOURCES == set(EVENT_TYPES)
    assert not set(PLANTED) & CHILD_SOURCES


@pytest.mark.parametrize("scene", ["Forest", None], ids=["scene-set", "empty-scene"])
@pytest.mark.parametrize("view_mode", ["per-child", "party"])
def test_c6_planted_non_approval_events_leave_the_child_view_unchanged(
    app: FastAPI, parent: TestClient, view_mode: str, scene: str | None
) -> None:
    # With no scene set, a fallback such as ``scene.title or activity.title`` would show the
    # planted activity title; with one set, it would hide behind the scene.
    options = PARTY_OPTIONS if view_mode == "party" else None
    cid, sid = open_session(parent, options=options, players=EIGHT_PLAYERS[:2])
    _set_character(parent, sid, "p1", "Captain Pebble")
    token = pair_child(app, parent, "party" if view_mode == "party" else "p1")
    if scene is not None:
        append_event(parent, cid, sid, "scene_set", {"title": scene, "detail": f"{SECRET}-scene"})
    before = _view(app, token)
    assert before["scene_title"] == (scene or "")
    for event_type, payloads in PLANTED.items():
        for data in payloads:
            append_event(parent, cid, sid, event_type, data)
            after = _view(app, token)
            assert _without_version(after) == _without_version(before), (event_type, data)
            assert after["version"] > before["version"]
            assert SECRET not in json.dumps(after), event_type
    # The transcript file is never read for the child view either.
    paths = app.state.engine.paths
    paths.transcript_file(cid, sid).write_text(
        json.dumps({"ts": "t", "text": f"{SECRET}-heard", "confidence": 1.0}) + "\n",
        encoding="utf-8",
    )
    assert _without_version(_view(app, token)) == _without_version(before)
    # The parent sees what the child does not (the planted events did land).
    parent_view = json.dumps(parent.get("/api/sessions/current").json())
    for marker in ("activity", "steer", *(["scene"] if scene is not None else [])):
        assert f"{SECRET}-{marker}" in parent_view, marker


def test_c6_anchor_each_approval_event_does_change_the_view(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    # The planted test above is not vacuous: each allowed source moves its own field.
    cid, sid = session
    token = pair_child(app, parent, "p1")
    _set_character(parent, sid, "p1", "Captain Pebble")
    assert _view(app, token)["me"]["name"] == "Captain Pebble"

    append_event(parent, cid, sid, "scene_set", {"title": "Forest", "detail": "hidden"})
    assert _view(app, token)["scene_title"] == "Forest"

    # Avatar: requested and ready changes nothing; approved shows it.
    append_event(
        parent, cid, sid, "image_requested", {"job_id": "job-1", "purpose": "avatar", "seat": "p1"}
    )
    append_event(parent, cid, sid, "image_ready", {"job_id": "job-1", "image_id": IMG_AVATAR})
    assert _view(app, token)["me"]["avatar_url"] is None
    append_event(parent, cid, sid, "image_approved", {"image_id": IMG_AVATAR})
    assert _view(app, token)["me"]["avatar_url"] is None  # image_approved alone is not enough
    append_event(
        parent,
        cid,
        sid,
        "avatar_approved",
        {"seat": "p1", "character_id": "captain-pebble", "image_id": IMG_AVATAR},
    )
    assert _view(app, token)["me"]["avatar_url"] == f"/api/files/{cid}/{sid}/{IMG_AVATAR}"

    # Scene picture: ready changes nothing; approved becomes the main picture.
    append_event(
        parent, cid, sid, "image_requested", {"job_id": "job-2", "purpose": "scene", "prompt": "x"}
    )
    append_event(parent, cid, sid, "image_ready", {"job_id": "job-2", "image_id": IMG_SCENE})
    assert _view(app, token)["main_image_url"] is None
    append_event(parent, cid, sid, "image_approved", {"image_id": IMG_SCENE})
    assert _view(app, token)["main_image_url"] == f"/api/files/{cid}/{sid}/{IMG_SCENE}"

    shown = append_event(
        parent, cid, sid, "action_set_shown", {"prompt": "Which way?", "choices": ["Left", "Up"]}
    )
    action_set = _view(app, token)["action_set"]
    assert action_set == {
        "id": f"act-{shown.seq}",
        "prompt": "Which way?",
        "choices": ["Left", "Up"],
        "my_pick": None,
        "quick": False,
    }


def test_c6_per_child_views_carry_no_data_of_another_seat(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    token_a = pair_child(app, parent, "p1", CHILD_A_PEER)
    token_b = pair_child(app, parent, "p2", CHILD_B_PEER)
    before = _view(app, token_a)
    _set_character(parent, sid, "p2", "Lady Fizz")
    append_event(
        parent, cid, sid, "image_requested", {"job_id": "job-1", "purpose": "avatar", "seat": "p2"}
    )
    append_event(parent, cid, sid, "image_ready", {"job_id": "job-1", "image_id": IMG_AVATAR})
    append_event(parent, cid, sid, "image_approved", {"image_id": IMG_AVATAR})
    append_event(
        parent,
        cid,
        sid,
        "avatar_approved",
        {"seat": "p2", "character_id": "lady-fizz", "image_id": IMG_AVATAR},
    )
    # An action set aimed at p2 only, and p2's pick.
    shown = append_event(
        parent,
        cid,
        sid,
        "action_set_shown",
        {"prompt": "Your move", "choices": ["Hop", "Skip"], "for_seat": "p2"},
    )
    append_event(
        parent,
        cid,
        sid,
        "action_picked",
        {"action_set_id": f"act-{shown.seq}", "seat": "p2", "choice_index": 1},
    )
    after = _view(app, token_a, CHILD_A_PEER)
    assert _without_version(after) == _without_version(before)
    for marker in ("Lady Fizz", "lady-fizz", IMG_AVATAR, "Your move", "p2"):
        assert marker not in json.dumps(after), marker
    # Anchor: p2's own device sees all of it, with its own pick.
    view_b = _view(app, token_b, CHILD_B_PEER)
    assert view_b["me"]["name"] == "Lady Fizz"
    assert view_b["me"]["avatar_url"] is not None
    assert view_b["action_set"]["my_pick"] == 1


def test_c6_an_action_set_for_everyone_shows_each_device_only_its_own_pick(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    token_a = pair_child(app, parent, "p1", CHILD_A_PEER)
    token_b = pair_child(app, parent, "p2", CHILD_B_PEER)
    shown = append_event(
        parent, cid, sid, "action_set_shown", {"prompt": "Go?", "choices": ["Yes", "No"]}
    )
    append_event(
        parent,
        cid,
        sid,
        "action_picked",
        {"action_set_id": f"act-{shown.seq}", "seat": "p2", "choice_index": 0},
    )
    assert _view(app, token_a, CHILD_A_PEER)["action_set"]["my_pick"] is None
    assert _view(app, token_b, CHILD_B_PEER)["action_set"]["my_pick"] == 0
    append_event(
        parent, cid, sid, "action_resolved", {"action_set_id": f"act-{shown.seq}", "outcome": "ok"}
    )
    assert _view(app, token_a, CHILD_A_PEER)["action_set"] is None


# --- C7: scopes on every route --------------------------------------------------------------------


def _api_routes(app: FastAPI) -> list[tuple[str, str]]:
    out = []
    for context in iter_route_contexts(app.routes):
        if not isinstance(context.original_route, APIRoute) or context.path is None:
            continue
        if context.path.startswith("/api"):
            out.extend((method, context.path) for method in sorted(context.methods or ()))
    return out


NO_TOKEN_ROUTES = {
    ("GET", "/api/auth/status"),
    ("POST", "/api/auth/pin/setup"),
    ("POST", "/api/auth/pin/login"),
    ("POST", "/api/auth/pair"),
}


def _fill(path: str, session: tuple[str, str]) -> str:
    values = {"cid": session[0], "sid": session[1], "seat": "p1"}
    return re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: values.get(m[1], "x"), path)


def test_c7_a_child_token_is_refused_on_every_parent_route_including_the_new_ones(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    token = pair_child(app, parent, "p1")
    parent_routes = [
        (m, p)
        for m, p in _api_routes(app)
        if (m, p) not in NO_TOKEN_ROUTES
        # The child routes, and the picture route that takes either token (test_files_gate.py).
        and not p.startswith(("/api/child/", "/api/files/"))
    ]
    for new in (
        ("POST", "/api/sessions/{sid}/players"),
        ("POST", "/api/sessions/{sid}/players/{seat}/character"),
        ("POST", "/api/sessions/{sid}/start"),
        ("GET", "/api/sessions/current"),
        ("POST", "/api/auth/pairing-codes"),
    ):
        assert new in parent_routes, new
    device = local_client(app, client=CHILD_A_PEER)
    for method, path in parent_routes:
        body = {"label": "Child C", "character_name": "Zip", "seat": "p1", "name": "x"}
        response = device.request(
            method, _fill(path, session), headers={TOKEN_HEADER: token}, json=body
        )
        assert _err(response) == (403, "auth_scope_forbidden"), (method, path)
    # Nothing was appended by any of those calls.
    events = app.state.engine.paths.events_file(*session).read_text(encoding="utf-8")
    assert "Child C" not in events
    assert "session_started" not in events


def test_c7_a_parent_token_is_refused_on_every_child_route(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    child_routes = [(m, p) for m, p in _api_routes(app) if p.startswith("/api/child/")]
    assert ("GET", VIEW) in child_routes
    for method, path in child_routes:
        assert _err(parent.request(method, path, json={})) == (403, "auth_scope_forbidden")
    no_token = local_client(app, client=CHILD_A_PEER)
    assert _err(no_token.get(VIEW)) == (401, "auth_required")


# --- C8: dead or misplaced child tokens -----------------------------------------------------------


def test_c8_a_token_for_a_seat_with_no_player_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    cid, sid = session
    ghost = _issue(app, now, TokenScope.child, campaign_id=cid, session_id=sid, seat="p3")
    unseated = _issue(app, now, TokenScope.child, campaign_id=cid, session_id=sid)
    assert _err(_get(app, ghost)) == (403, "child_seat_gone")
    assert _err(_get(app, unseated)) == (403, "child_seat_gone")
    # Anchor: the same kind of token for a seat that has a player works.
    real = _issue(app, now, TokenScope.child, campaign_id=cid, session_id=sid, seat="p2")
    assert _get(app, real).status_code == 200


def test_c8_a_token_whose_seat_does_not_fit_the_view_mode_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    cid, sid = session
    party_here = _issue(app, now, TokenScope.child, campaign_id=cid, session_id=sid, seat="party")
    assert _err(_get(app, party_here)) == (403, "child_seat_gone")
    append_event(parent, cid, sid, "session_ended")
    pcid, psid = open_session(parent, "Adventure 2", options=PARTY_OPTIONS, players=("Child A",))
    seat_there = _issue(app, now, TokenScope.child, campaign_id=pcid, session_id=psid, seat="p1")
    assert _err(_get(app, seat_there)) == (403, "child_seat_gone")


def test_c8_tokens_of_another_or_an_ended_session_are_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    cid, sid = session
    other = _issue(app, now, TokenScope.child, campaign_id=cid, session_id="session-002", seat="p1")
    assert _err(_get(app, other)) == (401, "auth_invalid")
    token = pair_child(app, parent, "p1")
    assert _get(app, token).status_code == 200
    append_event(parent, cid, sid, "session_ended")
    assert _err(_get(app, token)) == (401, "auth_invalid")
    # A token for the same seat of the next session's predecessor stays refused after a new
    # session opens with the same seat names.
    open_session(parent, "Adventure 2", players=("Child A",))
    assert _err(_get(app, token)) == (401, "auth_invalid")
