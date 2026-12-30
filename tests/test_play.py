"""The play loop by hand, through the FastAPI app: scene and cast, action sets, picks, resolve.

Every call is real HTTP through the app (parent token, child tokens from real pairing) against a
temporary data directory; the event log on disk is read back where the rule is about history.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dnd.api.play import PLAY_LIMITS
from dnd.config import REPO_ROOT, Settings
from dnd.core.auth import TOKEN_HEADER, TokenScope, issue_token
from dnd.core.errors import InvalidEventError
from dnd.core.pairing import PairRateLimiter
from dnd.db import connect
from dnd.game.events import MAX_ACTION_CHOICES, MIN_ACTION_CHOICES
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
    read_events,
)

LOOPBACK = ("127.0.0.1", 50000)
CHILD_A_PEER = ("192.168.1.30", 50000)
CHILD_B_PEER = ("192.168.1.31", 50000)
VIEW = "/api/child/view"
PICK = "/api/child/pick"
SECRET = "SECRET"
# The play limits spelled out here, not imported, so a change to a backend limit fails a test
# (test_the_backend_limits_are_the_spelled_out_ones) instead of moving the boundary tests with it.
EXPECTED_LIMITS = {
    "title": 80,
    "name": 60,
    "detail": 500,
    "prompt": 200,
    "choice": 80,
    "outcome": 300,
    "min_choices": 2,
    "max_choices": 4,
}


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


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}, body
    return response.status_code, body["error"]["code"]


def _set_character(parent: TestClient, sid: str, seat: str, name: str) -> None:
    response = parent.post(
        f"/api/sessions/{sid}/players/{seat}/character", json={"character_name": name}
    )
    assert response.status_code == 200, response.text


def _start(parent: TestClient, sid: str) -> None:
    response = parent.post(f"/api/sessions/{sid}/start")
    assert response.status_code == 200, response.text


@pytest.fixture
def session(parent: TestClient) -> tuple[str, str]:
    """A playing per-child session: p1 Captain Pebble (Child A), p2 Lady Fizz (Child B)."""
    cid, sid = open_session(parent, players=EIGHT_PLAYERS[:2])
    _set_character(parent, sid, "p1", "Captain Pebble")
    _set_character(parent, sid, "p2", "Lady Fizz")
    _start(parent, sid)
    return cid, sid


@pytest.fixture
def tokens(app: FastAPI, parent: TestClient, session: tuple[str, str]) -> tuple[str, str]:
    return pair_child(app, parent, "p1", CHILD_A_PEER), pair_child(app, parent, "p2", CHILD_B_PEER)


def _device(app: FastAPI, token: str, peer: tuple[str, int] = CHILD_A_PEER) -> TestClient:
    client = local_client(app, client=peer)
    client.headers[TOKEN_HEADER] = token
    return client


def _view(app: FastAPI, token: str, peer: tuple[str, int] = CHILD_A_PEER) -> dict[str, Any]:
    response = _device(app, token, peer).get(VIEW)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _pick(app: FastAPI, token: str, action_set_id: str, index: Any) -> Any:
    return _device(app, token).post(
        PICK, json={"action_set_id": action_set_id, "choice_index": index}
    )


def _parent_state(parent: TestClient) -> dict[str, Any]:
    response = parent.get("/api/sessions/current")
    assert response.status_code == 200, response.text
    state: dict[str, Any] = response.json()["state"]
    return state


def _show(parent: TestClient, sid: str, **body: Any) -> Any:
    body.setdefault("prompt", "Which way?")
    body.setdefault("choices", ["Over the bridge", "Under the bridge"])
    return parent.post(f"/api/sessions/{sid}/action-sets", json=body)


def _shown_id(parent: TestClient, sid: str, **body: Any) -> str:
    response = _show(parent, sid, **body)
    assert response.status_code == 201, response.text
    action_set_id: str = response.json()["id"]
    return action_set_id


def _resolve(parent: TestClient, sid: str, action_set_id: str, outcome: str = "They cross.") -> Any:
    return parent.post(
        f"/api/sessions/{sid}/action-sets/{action_set_id}/resolve", json={"outcome": outcome}
    )


def _state_op(parent: TestClient, sid: str, **body: Any) -> Any:
    return parent.post(f"/api/sessions/{sid}/state", json=body)


# --- the Done-when round trip --------------------------------------------------------------------


def test_round_trip_show_pick_by_each_child_resolve_and_every_action_logged(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    cid, sid = session
    token_a, token_b = tokens

    shown = _show(parent, sid, prompt="Which way?", choices=["Left", "Right", "Up"])
    assert shown.status_code == 201, shown.text
    act_id, shown_version = shown.json()["id"], shown.json()["version"]
    assert act_id == f"act-{shown_version}"

    # Each child token sees the buttons, with no pick yet.
    for token, peer in ((token_a, CHILD_A_PEER), (token_b, CHILD_B_PEER)):
        assert _view(app, token, peer)["action_set"] == {
            "id": act_id,
            "prompt": "Which way?",
            "choices": ["Left", "Right", "Up"],
            "my_pick": None,
            "quick": False,
        }

    # Each picks.
    pick_a = _pick(app, token_a, act_id, 0)
    assert pick_a.status_code == 200, pick_a.text
    pick_b = _device(app, token_b, CHILD_B_PEER).post(
        PICK, json={"action_set_id": act_id, "choice_index": 2}
    )
    assert pick_b.status_code == 200, pick_b.text
    assert pick_b.json()["version"] == pick_a.json()["version"] + 1

    # The parent view lists both picks by seat; each child sees only its own.
    current = _parent_state(parent)["action_set"]
    assert current["id"] == act_id
    assert current["picks"] == {"p1": 0, "p2": 2}
    view_a = _view(app, token_a, CHILD_A_PEER)
    view_b = _view(app, token_b, CHILD_B_PEER)
    assert view_a["action_set"]["my_pick"] == 0
    assert view_b["action_set"]["my_pick"] == 2
    assert "picks" not in json.dumps(view_a)

    # Resolve clears the buttons from both child views and records the outcome.
    resolved = _resolve(parent, sid, act_id, "They climb the hill.")
    assert resolved.status_code == 200, resolved.text
    assert _view(app, token_a, CHILD_A_PEER)["action_set"] is None
    assert _view(app, token_b, CHILD_B_PEER)["action_set"] is None
    assert _parent_state(parent)["action_set"] is None

    play_events = [
        (e["type"], e["data"])
        for e in read_events(app, cid, sid)
        if e["type"].startswith("action_")
    ]
    assert play_events == [
        ("action_set_shown", {"prompt": "Which way?", "choices": ["Left", "Right", "Up"]}),
        ("action_picked", {"action_set_id": act_id, "seat": "p1", "choice_index": 0}),
        ("action_picked", {"action_set_id": act_id, "seat": "p2", "choice_index": 2}),
        ("action_resolved", {"action_set_id": act_id, "outcome": "They climb the hill."}),
    ]
    # The event file is the source of truth: a rebuild matches the served state.
    assert app.state.engine.rebuild_state(cid, sid).to_dict() == _parent_state(parent)


# --- for_seat ------------------------------------------------------------------------------------


def test_an_action_set_for_one_seat_shows_only_on_that_seat(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    _cid, sid = session
    token_a, token_b = tokens
    act_id = _shown_id(parent, sid, prompt="Your move", choices=["Hop", "Skip"], for_seat="p2")
    assert _view(app, token_a, CHILD_A_PEER)["action_set"] is None
    assert _view(app, token_b, CHILD_B_PEER)["action_set"]["id"] == act_id
    assert "Your move" not in json.dumps(_view(app, token_a, CHILD_A_PEER))
    assert _parent_state(parent)["action_set"]["for_seat"] == "p2"
    # A seat the set is not for cannot pick on it; the seat it is for can.
    assert _err(_pick(app, token_a, act_id, 0)) == (403, "action_set_not_for_seat")
    assert (
        _device(app, token_b, CHILD_B_PEER)
        .post(PICK, json={"action_set_id": act_id, "choice_index": 1})
        .is_success
    )
    assert _parent_state(parent)["action_set"]["picks"] == {"p2": 1}


def test_the_party_screen_sees_every_action_set_and_picks_as_party(
    app: FastAPI, parent: TestClient
) -> None:
    cid, sid = open_session(parent, options=PARTY_OPTIONS, players=EIGHT_PLAYERS[:2])
    _start(parent, sid)
    token = pair_child(app, parent, "party")
    for_p1 = _shown_id(parent, sid, prompt="Captain's turn", choices=["Wave", "Bow"], for_seat="p1")
    view = _view(app, token)
    assert view["action_set"]["id"] == for_p1
    assert view["action_set"]["prompt"] == "Captain's turn"
    assert _pick(app, token, for_p1, 1).status_code == 200
    assert _view(app, token)["action_set"]["my_pick"] == 1
    assert _parent_state(parent)["action_set"]["picks"] == {"party": 1}
    picked = [e["data"] for e in read_events(app, cid, sid) if e["type"] == "action_picked"]
    assert picked == [{"action_set_id": for_p1, "seat": "party", "choice_index": 1}]
    # An action set for everyone shows too.
    everyone = _shown_id(parent, sid)
    assert _view(app, token)["action_set"]["id"] == everyone


def test_for_seat_must_be_a_seat_with_a_player(
    parent: TestClient, session: tuple[str, str]
) -> None:
    sid = session[1]
    assert _err(_show(parent, sid, for_seat="p3")) == (404, "seat_not_found")
    for bad in ("p9", "party", "P1", ""):
        assert _err(_show(parent, sid, for_seat=bad)) == (400, "invalid_id"), bad
    assert _parent_state(parent)["action_set"] is None


# --- pick rules ----------------------------------------------------------------------------------


def test_a_later_pick_replaces_the_earlier_one(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    sid = session[1]
    token_a, _ = tokens
    act_id = _shown_id(parent, sid)
    assert _pick(app, token_a, act_id, 0).status_code == 200
    assert _pick(app, token_a, act_id, 1).status_code == 200
    assert _parent_state(parent)["action_set"]["picks"] == {"p1": 1}
    assert _view(app, token_a)["action_set"]["my_pick"] == 1


def test_a_pick_on_a_replaced_or_resolved_set_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    cid, sid = session
    token_a, _ = tokens
    first = _shown_id(parent, sid)
    second = _shown_id(parent, sid, prompt="Now what?", choices=["Sing", "Dance"])
    assert first != second
    assert _err(_pick(app, token_a, first, 0)) == (409, "action_set_not_current")
    # Showing a new set replaces the old one on screen.
    assert _view(app, token_a)["action_set"]["id"] == second
    assert _resolve(parent, sid, second).status_code == 200
    assert _err(_pick(app, token_a, second, 0)) == (409, "action_set_not_current")
    # A resolved set cannot be resolved twice, and an old one not at all.
    assert _err(_resolve(parent, sid, second)) == (409, "action_set_not_current")
    assert _err(_resolve(parent, sid, first)) == (409, "action_set_not_current")
    assert _err(_pick(app, token_a, "act-999", 0)) == (409, "action_set_not_current")
    assert not [e for e in read_events(app, cid, sid) if e["type"] == "action_picked"]


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        (-1, (422, "invalid_choice")),
        (2, (422, "invalid_choice")),
        (True, (422, "invalid_request")),
        ("0", (422, "invalid_request")),
        (0.0, (422, "invalid_request")),
        (None, (422, "invalid_request")),
    ],
)
def test_a_pick_needs_a_valid_choice_index(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    tokens: tuple[str, str],
    index: Any,
    expected: tuple[int, str],
) -> None:
    act_id = _shown_id(parent, session[1])
    assert _err(_pick(app, tokens[0], act_id, index)) == expected
    assert _parent_state(parent)["action_set"]["picks"] == {}


def test_a_pick_names_a_well_formed_action_set_and_no_seat(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    act_id = _shown_id(parent, session[1])
    device = _device(app, tokens[0])
    assert _err(device.post(PICK, json={"action_set_id": "act-0", "choice_index": 0})) == (
        400,
        "invalid_id",
    )
    assert _err(device.post(PICK, json={"action_set_id": "../x", "choice_index": 0})) == (
        400,
        "invalid_id",
    )
    # The device cannot pick for another seat: there is no seat field.
    response = device.post(PICK, json={"action_set_id": act_id, "choice_index": 0, "seat": "p2"})
    assert _err(response) == (422, "invalid_request")
    assert _parent_state(parent)["action_set"]["picks"] == {}


def test_picks_are_published_to_the_parent_feed(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    sid = session[1]
    host = f"127.0.0.1:{app.state.settings.port}"
    act_id = _shown_id(parent, sid)
    with parent.websocket_connect("/ws", headers={"host": host, "origin": f"http://{host}"}) as ws:
        ws.send_json({"type": "auth", "token": parent.headers[TOKEN_HEADER]})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "subscribe", "topics": ["picks"]})
        assert ws.receive_json()["type"] == "subscribed"
        assert _pick(app, tokens[0], act_id, 1).status_code == 200
        message = ws.receive_json()
        assert message["topic"] == "picks"
        assert message["payload"] == {"action_set_id": act_id, "picks": {"p1": 1}}
        assert (
            _device(app, tokens[1], CHILD_B_PEER)
            .post(PICK, json={"action_set_id": act_id, "choice_index": 0})
            .is_success
        )
        assert ws.receive_json()["payload"] == {
            "action_set_id": act_id,
            "picks": {"p1": 1, "p2": 0},
        }


# --- scene and cast ------------------------------------------------------------------------------


def test_scene_and_cast_ops_update_the_parent_view_and_only_the_scene_title_reaches_a_child(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    cid, sid = session
    token_a, _ = tokens
    ops: list[dict[str, Any]] = [
        {"op": "set_scene", "title": "Mossy Glade", "detail": f"{SECRET}-scene-detail"},
        {"op": "set_activity", "title": f"{SECRET}-activity", "detail": f"{SECRET}-act-detail"},
        {"op": "add_npc", "name": f"{SECRET}-Bramble", "detail": f"{SECRET}-npc-detail"},
        {"op": "add_enemy", "name": f"{SECRET}-Grumblecap", "detail": f"{SECRET}-enemy-detail"},
        {"op": "add_npc", "name": "Old Teapot"},
    ]
    for body in ops:
        response = _state_op(parent, sid, **body)
        assert response.status_code == 200, (body, response.text)
    state = _parent_state(parent)
    assert state["scene"] == {"title": "Mossy Glade", "detail": f"{SECRET}-scene-detail"}
    assert state["activity"]["title"] == f"{SECRET}-activity"
    assert state["npcs"] == [
        {"name": f"{SECRET}-Bramble", "detail": f"{SECRET}-npc-detail"},
        {"name": "Old Teapot", "detail": ""},
    ]
    assert state["enemies"] == [
        {"name": f"{SECRET}-Grumblecap", "detail": f"{SECRET}-enemy-detail"}
    ]

    view = _view(app, token_a)
    assert view["scene_title"] == "Mossy Glade"
    assert SECRET not in json.dumps(view)

    # Remove (names compare without case; the stored spelling is logged).
    assert _state_op(parent, sid, op="remove_npc", name="old teapot").status_code == 200
    assert _state_op(parent, sid, op="remove_enemy", name=f"{SECRET}-grumblecap").is_success
    state = _parent_state(parent)
    assert [n["name"] for n in state["npcs"]] == [f"{SECRET}-Bramble"]
    assert state["enemies"] == []
    removed = [e["data"] for e in read_events(app, cid, sid) if e["type"].endswith("_removed")]
    assert removed == [{"name": "Old Teapot"}, {"name": f"{SECRET}-Grumblecap"}]


def test_cast_names_are_unique_and_removing_a_missing_one_is_refused(
    parent: TestClient, session: tuple[str, str]
) -> None:
    sid = session[1]
    assert _state_op(parent, sid, op="add_enemy", name="Sock Goblin").is_success
    assert _err(_state_op(parent, sid, op="add_enemy", name="sock  goblin")) == (
        409,
        "cast_name_taken",
    )
    # NPCs and enemies are separate lists.
    assert _state_op(parent, sid, op="add_npc", name="Sock Goblin").is_success
    assert _err(_state_op(parent, sid, op="remove_npc", name="Nobody")) == (
        404,
        "cast_member_not_found",
    )


@pytest.mark.parametrize(
    "body",
    [
        {"op": "set_scene"},  # no title
        {"op": "set_scene", "name": "x", "title": "Cave"},  # a field the op does not use
        {"op": "add_npc", "title": "Cave"},
        {"op": "remove_enemy", "name": "x", "detail": "y"},
        {"op": "set_mood", "title": "Cave"},  # unknown op
        {"op": "set_scene", "title": "Cave", "extra": 1},
        {"op": "set_scene", "title": 5},
        {"op": "set_scene", "title": "x" * (EXPECTED_LIMITS["title"] + 1)},
        {"op": "add_npc", "name": "x" * (EXPECTED_LIMITS["name"] + 1)},
        {"op": "add_npc", "name": "Quillet", "detail": "x" * (EXPECTED_LIMITS["detail"] + 1)},
    ],
)
def test_state_ops_refuse_malformed_bodies(
    app: FastAPI, parent: TestClient, session: tuple[str, str], body: dict[str, Any]
) -> None:
    before = len(read_events(app, *session))
    assert _err(_state_op(parent, session[1], **body)) == (422, "invalid_request")
    assert len(read_events(app, *session)) == before


def test_action_sets_refuse_wrong_choice_counts_and_overlong_text(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    sid = session[1]
    too_few = ["a"] * (EXPECTED_LIMITS["min_choices"] - 1)
    too_many = ["a"] * (EXPECTED_LIMITS["max_choices"] + 1)
    for choices in (too_few, too_many, []):
        assert _err(_show(parent, sid, choices=choices)) == (422, "invalid_request")
    assert _err(_show(parent, sid, choices=["ok", "x" * (EXPECTED_LIMITS["choice"] + 1)])) == (
        422,
        "invalid_request",
    )
    assert _err(_show(parent, sid, prompt="x" * (EXPECTED_LIMITS["prompt"] + 1))) == (
        422,
        "invalid_request",
    )
    assert _err(_show(parent, sid, choices=["ok", " \u202e "])) == (422, "invalid_name")
    assert _parent_state(parent)["action_set"] is None
    act_id = _shown_id(parent, sid, choices=["a", "b", "c", "d"])
    long_outcome = "x" * (EXPECTED_LIMITS["outcome"] + 1)
    assert _err(_resolve(parent, sid, act_id, long_outcome)) == (422, "invalid_request")
    assert _err(_resolve(parent, sid, act_id, "  ")) == (422, "invalid_name")
    assert _err(_resolve(parent, sid, "nope", "ok")) == (400, "invalid_id")


def test_every_play_route_cleans_its_text(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    # The cleaning rules themselves are tested once (test_lobby); this checks each route uses them.
    cid, sid = session
    dirty, clean = "Moon\u202e  Pond", "Moon Pond"
    assert _state_op(parent, sid, op="set_scene", title=dirty).is_success
    act_id = _shown_id(parent, sid, prompt=dirty, choices=[dirty, "Swim"])
    assert _resolve(parent, sid, act_id, dirty).is_success
    assert _parent_state(parent)["scene"]["title"] == clean
    events = read_events(app, cid, sid)
    shown = next(e for e in events if e["type"] == "action_set_shown")
    assert shown["data"] == {"prompt": clean, "choices": [clean, "Swim"]}
    resolved = next(e for e in events if e["type"] == "action_resolved")
    assert resolved["data"]["outcome"] == clean
    # The optional detail of every op that takes one.
    dirty, clean = "Deep\x07\u202e  Water", "Deep Water"  # a control character and an override
    for op, key, value, event_type in (
        ("set_scene", "title", "Cave", "scene_set"),
        ("set_activity", "title", "Hide", "activity_set"),
        ("add_npc", "name", "Quillet", "npc_added"),
        ("add_enemy", "name", "Imp", "enemy_added"),
    ):
        assert _state_op(parent, sid, op=op, **{key: value, "detail": dirty}).is_success, op
        stored = [e for e in read_events(app, cid, sid) if e["type"] == event_type][-1]
        assert stored["data"] == {key: value, "detail": clean}, op
    # A detail of only joiners and spaces renders blank, so it is stored blank.
    for op, key, value, event_type in (
        ("set_scene", "title", "Pool", "scene_set"),
        ("add_npc", "name", "Wren", "npc_added"),
    ):
        response = _state_op(parent, sid, op=op, **{key: value, "detail": " \u200d\u200c "})
        assert response.is_success, op
        stored = [e for e in read_events(app, cid, sid) if e["type"] == event_type][-1]
        assert stored["data"] == {key: value, "detail": ""}, op
    assert _err(_state_op(parent, sid, op="set_scene", title="\u200d")) == (422, "invalid_name")


# --- only while playing --------------------------------------------------------------------------


def _every_play_call(parent: TestClient, sid: str) -> list[Any]:
    return [
        _state_op(parent, sid, op="set_scene", title="Cave"),
        _state_op(parent, sid, op="add_enemy", name="Puddle Imp"),
        _show(parent, sid),
        _resolve(parent, sid, "act-1"),
    ]


def test_play_routes_are_refused_before_start(app: FastAPI, parent: TestClient) -> None:
    cid, sid = open_session(parent, players=EIGHT_PLAYERS[:2])
    token = pair_child(app, parent, "p1")
    for response in _every_play_call(parent, sid):
        assert _err(response) == (409, "session_not_playing")
    # A planted action set (as a later suggestion approval could show) still cannot be picked.
    planted = append_event(
        parent, cid, sid, "action_set_shown", {"prompt": "", "choices": ["a", "b"]}
    )
    assert _err(_pick(app, token, f"act-{planted.seq}", 0)) == (409, "session_not_playing")
    types = [e["type"] for e in read_events(app, cid, sid)]
    assert "scene_set" not in types and "action_picked" not in types


def test_play_routes_are_refused_after_the_session_ended(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    cid, sid = session
    act_id = _shown_id(parent, sid)
    append_event(parent, cid, sid, "session_ended")
    for response in _every_play_call(parent, sid):
        assert _err(response) == (409, "session_not_open")
    # The child token died with the session.
    assert _err(_pick(app, tokens[0], act_id, 0)) == (401, "auth_invalid")


def test_a_child_token_cannot_use_the_parent_play_routes_and_a_parent_cannot_pick(
    app: FastAPI, parent: TestClient, session: tuple[str, str], tokens: tuple[str, str]
) -> None:
    sid = session[1]
    device = _device(app, tokens[0])
    act_id = _shown_id(parent, sid)
    for path, body in (
        (f"/api/sessions/{sid}/state", {"op": "set_scene", "title": "Cave"}),
        (f"/api/sessions/{sid}/action-sets", {"prompt": "", "choices": ["a", "b"]}),
        (f"/api/sessions/{sid}/action-sets/{act_id}/resolve", {"outcome": "ok"}),
    ):
        assert _err(device.post(path, json=body)) == (403, "auth_scope_forbidden"), path
    response = parent.post(PICK, json={"action_set_id": act_id, "choice_index": 0})
    assert _err(response) == (403, "auth_scope_forbidden")
    assert _parent_state(parent)["action_set"]["picks"] == {}


@pytest.mark.parametrize(
    "data",
    [
        {"prompt": "", "choices": ["only one"]},
        {"prompt": "", "choices": ["a", "b", "c", "d", "e"]},
        {"prompt": "", "choices": ["a", ""]},
        {"prompt": "", "choices": ["a", 2]},
        {"prompt": "", "choices": "ab"},
        {"prompt": 3, "choices": ["a", "b"]},
        {"prompt": "", "choices": ["a", "b"], "for_seat": "party"},
    ],
)
def test_the_writer_refuses_a_malformed_action_set_from_any_producer(
    app: FastAPI, parent: TestClient, session: tuple[str, str], data: dict[str, Any]
) -> None:
    with pytest.raises(InvalidEventError):
        append_event(parent, *session, "action_set_shown", data)
    assert not [e for e in read_events(app, *session) if e["type"] == "action_set_shown"]


# --- shared limits -------------------------------------------------------------------------------


def test_the_backend_limits_are_the_spelled_out_ones() -> None:
    assert dict(PLAY_LIMITS) == EXPECTED_LIMITS
    assert (EXPECTED_LIMITS["min_choices"], EXPECTED_LIMITS["max_choices"]) == (
        MIN_ACTION_CHOICES,
        MAX_ACTION_CHOICES,
    )


def test_frontend_play_limits_match_the_backend() -> None:
    text = (REPO_ROOT / "frontend" / "src" / "shared" / "types.ts").read_text(encoding="utf-8")
    start = text.index("export const PLAY_LIMITS = {")
    block = text[start : text.index("} as const;", start)]
    pairs = {k: int(v) for k, v in re.findall(r"^\s+(\w+): (\d+),", block, re.MULTILINE)}
    assert pairs == dict(PLAY_LIMITS)
