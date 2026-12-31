"""Encounters through parent and child routes, replay, and the fake text provider."""

import json

import pytest

from dnd.core.errors import InvalidEventError
from dnd.game.engine import validate_event_input
from dnd.game.events import Event
from dnd.game.state import GameState, apply, fold
from dnd.storage.eventlog import read_event_log
from helpers import PARTY_OPTIONS, append_event, open_session, pair_child, read_events

ORDER = [
    {"kind": "seat", "id": "p1"},
    {"kind": "seat", "id": "p2"},
    {"kind": "enemy", "id": "Zimblet"},
]


def setup(client, *, party=False):
    cid, sid = open_session(
        client, options=PARTY_OPTIONS if party else None, players=("Child A", "Child B")
    )
    base = f"/api/sessions/{sid}"
    for seat, name in (("p1", "Vemlin"), ("p2", "Nuvrel")):
        client.post(
            base + f"/players/{seat}/character", json={"character_name": name}
        ).raise_for_status()
    client.post(base + "/start").raise_for_status()
    client.post(base + "/state", json={"op": "add_enemy", "name": "Zimblet"}).raise_for_status()
    return cid, sid, base


def prompt_turn(client, base):
    app = client.app
    ai = app.state.suggester
    client.portal.call(ai.tick)
    client.post(base + "/suggest-now").raise_for_status()

    async def batch():
        await ai.tick()
        if ai.job:
            await ai.job

    client.portal.call(batch)
    prompt = ai.providers["claude"].calls[-1][0]
    game = json.loads(prompt.split("Game data: ")[1].splitlines()[0])["game"]
    return game["current_turn"]


@pytest.mark.parametrize("party", [False, True])
def test_unnamed_turn_uses_neutral_name_for_children_and_suggestions(client, party):
    _, sid = open_session(
        client, options=PARTY_OPTIONS if party else None, players=("Child A", "Child B")
    )
    base = f"/api/sessions/{sid}"
    client.post(base + "/start").raise_for_status()
    client.post(base + "/encounter", json={"op": "start", "order": [ORDER[1]]}).raise_for_status()
    seats = ("party",) if party else ("p1", "p2")
    for seat in seats:
        headers = {"X-Dnd-Token": pair_child(client.app, client, seat)}
        view = client.get("/api/child/view", headers=headers).json()
        expected = {"current_name": "Someone", "mine": seat == "p2"}
        if party:
            expected["party_seat"] = "p2"
        assert view["turn"] == expected
    assert prompt_turn(client, base) == "Someone"


def test_rounds_record_picks_and_only_outcomes_use_the_turn(client):
    cid, sid, base = setup(client)
    app = client.app
    child = {"X-Dnd-Token": pair_child(app, client, "p1")}
    client.post(base + "/encounter", json={"op": "start", "order": ORDER}).raise_for_status()
    buttons = base + "/action-sets"
    body = {"prompt": "Cross?", "choices": ["Jump", "Climb"], "for_seat": "p1"}

    def show_and_pick():
        shown = client.post(buttons, json=body).json()["id"]
        client.post(
            "/api/child/pick", headers=child, json={"action_set_id": shown, "choice_index": 1}
        ).raise_for_status()
        return shown

    first = show_and_pick()
    second = show_and_pick()
    resolve = buttons + "/" + second + "/resolve"
    for index in (-1, 2):
        assert client.post(resolve, json={"choice_index": index}).status_code == 422
    assert client.post(resolve, headers=child, json={}).status_code == 403
    client.post(resolve, json={}).raise_for_status()
    parent = client.get("/api/sessions/current").json()
    assert parent["state"]["encounter"]["index"] == 0
    assert not any(e["type"] == "turn_advanced" for e in read_events(app, cid, sid))
    recent, replaced = parent["rounds"]
    assert (recent["id"], recent["result"], recent["picks"]) == (second, "taken_down", {"p1": 1})
    assert (replaced["id"], replaced["result"], replaced["picks"]) == (first, "replaced", {"p1": 1})
    third = show_and_pick()
    client.post(buttons + "/" + third + "/resolve", json={"choice_index": 0}).raise_for_status()
    parent = client.get("/api/sessions/current").json()
    assert parent["state"]["encounter"]["index"] == 1
    assert parent["rounds"][0]["choice_index"] == 0
    assert parent["rounds"][0]["outcome"] == "Jump"
    assert parent["rounds"][0]["picks"] == {"p1": 1}
    device = client.get("/api/child/view", headers=child).json()
    assert device["action_set"] is None
    assert "rounds" not in device and "Cross?" not in json.dumps(device)


@pytest.mark.parametrize(
    "after",
    ["undo", "show", "next", "end", "restart", "remove_enemy", "add_enemy", "session_end"],
)
def test_undo_restores_only_the_last_round(client, after):
    _, _, base = setup(client)
    app = client.app
    child = {"X-Dnd-Token": pair_child(app, client, "p1")}
    second = {"X-Dnd-Token": pair_child(app, client, "p2")}
    start = {"op": "start", "order": ORDER}
    client.post(base + "/encounter", json=start).raise_for_status()
    buttons = base + "/action-sets"
    body = {"prompt": "Where?", "choices": ["Up", "Down"], "for_seat": "p1"}
    shown = client.post(buttons, json=body).json()["id"]
    client.post(
        "/api/child/pick", headers=child, json={"action_set_id": shown, "choice_index": 1}
    ).raise_for_status()
    device_before = client.get("/api/child/view", headers=child).json()
    root = buttons + "/" + shown
    client.post(root + "/resolve", json={"choice_index": 0}).raise_for_status()
    reopen = root + "/reopen"
    assert client.post(reopen, headers=child).status_code == 403
    current = client.get("/api/sessions/current").json()
    assert client.post(buttons + "/act-999/reopen").status_code == 409
    assert current["undo_action_set_id"] == shown
    assert current["state"]["encounter"]["index"] == 1
    if after == "undo":
        client.post(reopen).raise_for_status()
        current = client.get("/api/sessions/current").json()
        assert current["undo_action_set_id"] is None
        assert current["rounds"] == []
        assert current["state"]["encounter"]["index"] == 0
        assert current["state"]["action_set"]["picks"] == {"p1": 1}
        back = client.get("/api/child/view", headers=child).json()
        assert back["action_set"] == device_before["action_set"]
        assert back["turn"] == device_before["turn"]
        assert client.get("/api/child/view", headers=second).json()["action_set"] is None
    elif after == "show":
        client.post(buttons, json=body).raise_for_status()
    elif after == "next":
        client.post(base + "/encounter", json={"op": "next"}).raise_for_status()
    elif after in ("end", "restart"):
        client.post(base + "/encounter", json={"op": "end"}).raise_for_status()
        if after == "restart":
            client.post(base + "/encounter", json=start).raise_for_status()
    elif after == "session_end":
        client.post(base + "/end").raise_for_status()
    else:
        name = "Zimblet" if after == "remove_enemy" else "Velrim"
        client.post(base + "/state", json={"op": after, "name": name}).raise_for_status()
    assert client.post(reopen).status_code == 409


def test_encounter_from_play_to_free_play(client):
    cid, sid, base = setup(client)
    app = client.app
    path = base + "/encounter"
    tokens = [{"X-Dnd-Token": pair_child(app, client, seat)} for seat in ("p1", "p2")]

    def views():
        return [client.get("/api/child/view", headers=token).json() for token in tokens]

    def resolve(**target):
        shown = client.post(
            base + "/action-sets", json={"prompt": "", "choices": ["Hop", "Hum"], **target}
        )
        shown.raise_for_status()
        if target.get("for_seat") == "p1":
            first, second = views()
            assert first["action_set"]["quick"] is target.get("quick", False)
            assert second["action_set"] is None
        url = base + "/action-sets/" + shown.json()["id"] + "/resolve"
        response = client.post(url, json={"outcome": "The vimbrel hums."})
        response.raise_for_status()
        assert response.json()["version"] == read_events(app, cid, sid)[-1]["seq"]

    append_event(
        client,
        cid,
        sid,
        "suggestion_offered",
        {
            "suggestion": {"kind": "enemy", "title": "Unseen glimble", "detail": "Never approved."},
        },
    )
    client.post(path, json={"op": "start", "order": ORDER}).raise_for_status()
    first, second = views()
    assert first["turn"] == {"current_name": "Vemlin", "mine": True}
    assert second["turn"] == {"current_name": "Vemlin", "mine": False}
    assert first["me"]["seat"] == "p1" and second["me"]["seat"] == "p2"
    assert first["party"] == second["party"] == []
    for view in (first, second):
        for secret in ("Zimblet", "Unseen glimble", "Never approved.", "Child A", "Child B"):
            assert secret not in json.dumps(view)
    for payload in ({"op": "start", "order": ORDER}, {"op": "next"}, {"op": "end"}):
        assert client.post(path, json=payload, headers=tokens[0]).status_code == 403

    resolve(for_seat="p1", quick=True)
    resolve(for_seat="p2")
    resolve()
    assert views()[0]["turn"] == {"current_name": "Vemlin", "mine": True}
    assert not any(e["type"] == "turn_advanced" for e in read_events(app, cid, sid))
    resolve(for_seat="p1")
    assert views()[1]["turn"] == {"current_name": "Nuvrel", "mine": True}
    assert prompt_turn(client, base) == "Nuvrel"
    resolve(for_seat="p2")
    assert [v["turn"] for v in views()] == [{"current_name": "Zimblet", "mine": False}] * 2
    resolve(for_seat="p1")
    log = read_event_log(app.state.engine.paths.events_file(cid, sid))
    # A restart between resolution and its turn notification must also recover the turn.
    for i, event in enumerate(log.events):
        if event.type == "turn_advanced":
            partial = fold(log.events[:i])
            assert partial.action_set is None
            assert partial.encounter == {"order": ORDER, "index": event.data["index"]}
    assert fold(log.events).encounter == {"order": ORDER, "index": 2}
    assert [e.data for e in log.events if e.type == "turn_advanced"] == [{"index": 1}, {"index": 2}]
    app.state.engine.forget(cid, sid)
    assert client.get("/api/sessions/current").json()["state"]["encounter"] == {
        "order": ORDER,
        "index": 2,
    }
    client.post(path, json={"op": "next"}).raise_for_status()
    assert views()[0]["turn"] == {"current_name": "Vemlin", "mine": True}
    client.post(path, json={"op": "end"}).raise_for_status()
    assert [v["turn"] for v in views()] == [None, None]
    assert client.get("/api/sessions/current").json()["state"]["encounter"] is None


@pytest.mark.parametrize(
    "order",
    [
        [],
        [{"kind": "seat", "id": "p3"}],
        [{"kind": "enemy", "id": "Nimvlin"}],
        [{"kind": "enemy", "id": "Zimblet"}] * 2,
        [{"kind": "seat", "id": "p1"}] * 2,
        [{"kind": "npc", "id": "Vemlin"}],
    ],
)
def test_invalid_start_records_nothing(client, order):
    cid, sid, base = setup(client)
    before = read_events(client.app, cid, sid)
    assert client.post(base + "/encounter", json={"op": "start", "order": order}).status_code == 422
    assert read_events(client.app, cid, sid) == before


def test_party_turn_and_enemy_removal(client):
    _, _, base = setup(client, party=True)
    party = {"X-Dnd-Token": pair_child(client.app, client, "party")}
    path = base + "/encounter"

    def state():
        return client.get("/api/sessions/current").json()["state"]["encounter"]

    def remove(name):
        client.post(base + "/state", json={"op": "remove_enemy", "name": name}).raise_for_status()

    for enemy in ("Rimvlin", "Pemvor"):
        client.post(base + "/state", json={"op": "add_enemy", "name": enemy}).raise_for_status()
    order = [{"kind": "enemy", "id": "Rimvlin"}, *ORDER, {"kind": "enemy", "id": "Pemvor"}]
    client.post(path, json={"op": "start", "order": order}).raise_for_status()
    client.post(path, json={"op": "next"}).raise_for_status()
    remove("Rimvlin")
    assert state() == {"order": order[1:], "index": 0}
    party_view = client.get("/api/child/view", headers=party).json()
    assert [p["name"] for p in party_view["party"]] == ["Vemlin", "Nuvrel"]
    assert party_view["turn"] == {"current_name": "Vemlin", "mine": False, "party_seat": "p1"}
    for _ in range(2):
        client.post(path, json={"op": "next"}).raise_for_status()
    remove("Zimblet")
    assert client.get("/api/child/view", headers=party).json()["turn"] == {
        "current_name": "Pemvor",
        "mine": False,
    }
    remove("Pemvor")
    assert state() == {"order": ORDER[:2], "index": 0}
    client.post(path, json={"op": "end"}).raise_for_status()
    client.post(base + "/state", json={"op": "add_enemy", "name": "Zimblet"}).raise_for_status()
    client.post(path, json={"op": "start", "order": [ORDER[-1]]}).raise_for_status()
    remove("Zimblet")
    assert state() is None


def test_encounter_operations_follow_phase_and_active_encounter(client):
    cid, sid = open_session(client, players=("Child A",))
    base = f"/api/sessions/{sid}"
    path = base + "/encounter"
    start = {"op": "start", "order": [{"kind": "seat", "id": "p1"}]}
    assert client.post(path, json=start).status_code == 409
    client.post(base + "/start").raise_for_status()
    for op in ("next", "end"):
        assert client.post(path, json={"op": op}).status_code == 422
    client.post(path, json=start).raise_for_status()
    assert client.post(path, json=start).status_code == 422
    assert client.post(path, json={"op": "next", "order": ORDER}).status_code == 422
    client.post(base + "/end", params={"campaign_id": cid}).raise_for_status()
    assert client.app.state.engine.peek_state(cid, sid).encounter is None


def test_fold_skips_absent_seat_without_exposing_a_missing_character():
    state = GameState(status="playing", players=[{"seat": "p2", "name": "Nuvrel"}])
    state.encounter = {"order": ORDER[:2], "index": 0}
    updated = apply(state, Event(9, "now", "steer_note", {"text": "Private"}))
    assert updated.encounter == {"order": [{"kind": "seat", "id": "p2"}], "index": 0}


@pytest.mark.parametrize("value", ["false", 1, None])
def test_quick_must_be_a_boolean_in_both_route_and_writer(client, value):
    _, _, base = setup(client)
    body = {"prompt": "", "choices": ["Hop", "Hum"], "quick": value}
    assert client.post(base + "/action-sets", json=body).status_code == 422
    with pytest.raises(InvalidEventError):
        validate_event_input("action_set_shown", body)


def test_replay_ignores_malformed_encounter_data():
    events = [
        Event(1, "now", "session_started", {}),
        Event(2, "now", "enemy_added", {"name": "Zimblet"}),
    ]
    # A malformed order cannot plant an enemy name in the child's banner.
    for order in (
        None,
        [],
        ["p1"],
        [{"kind": "enemy", "id": "Zimblet", "extra": 1}],
        [{"kind": [], "id": "p1"}],
        [{"kind": "enemy", "id": "Unseen"}],
    ):
        assert (
            fold([*events, Event(3, "now", "encounter_started", {"order": order})]).encounter
            is None
        )
    state = fold([*events, Event(3, "now", "encounter_started", {"order": [ORDER[-1]]})])
    lobby = GameState(enemies=[{"name": "Zimblet"}])
    assert (
        apply(lobby, Event(1, "now", "encounter_started", {"order": [ORDER[-1]]})).encounter is None
    )
    two = GameState(status="playing", players=[{"seat": "p1"}, {"seat": "p2"}])
    two.encounter = {"order": ORDER[:2], "index": 0}
    unchanged = apply(two, Event(1, "now", "turn_advanced", {"index": True}))
    assert unchanged.encounter == {"order": ORDER[:2], "index": 0}
    for index in (-1, 1, True, "0", None):
        assert apply(state, Event(4, "now", "turn_advanced", {"index": index})).encounter == {
            "order": [ORDER[-1]],
            "index": 0,
        }
