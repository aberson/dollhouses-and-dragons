"""A controlled clock drives the real app with two fake text providers."""

import asyncio
import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from dnd.ai.suggester import Suggester, parse_batch
from dnd.game.state import GameState
from helpers import VALID_OPTIONS, local_client, make_app, open_session, pair_child, read_events
from test_ws import authed


def card(kind="scene", title="Mimble grove", **fields):
    return {"kind": kind, "title": title, "detail": "A friendly glimfin waves.", **fields}


class Session:
    def __init__(self, client, now):
        self.client = client
        self.now = now
        self.ai = client.app.state.suggester
        self.ai.timer_clock = lambda: self.now[0]
        self.claude = self.ai.providers["claude"]
        self.codex = self.ai.providers["codex"]
        self.cid, self.sid = open_session(
            client,
            options={**VALID_OPTIONS, "seed": {"setting": "Yomble orchard"}},
            players=("Child A",),
        )
        self.base = f"/api/sessions/{self.sid}"
        self.advance(0)

    def play(self):
        self.client.post(self.base + "/start").raise_for_status()
        self.advance(0)

    def advance(self, seconds):
        self.now[0] += seconds

        async def tick():
            await self.ai.tick()
            if self.ai.standing.job:
                await self.ai.standing.job
            if self.ai.job:
                await self.ai.job
            await self.ai.tick()

        self.client.portal.call(tick)

    def visible(self):
        return self.client.get("/api/sessions/current").json()["suggestions"]

    def offer(self, *cards):
        self.claude.reply = json.dumps({"suggestions": cards})
        self.client.post(self.base + "/suggest-now").raise_for_status()
        self.advance(0)
        return self.visible()[0]["id"]

    def approve(self, wanted, **kwargs):
        return self.client.post(f"{self.base}/suggestions/{wanted}/approve", **kwargs)

    def put(self, **values):
        self.client.put("/api/settings", json=values).raise_for_status()


@pytest.fixture
def game(settings, authorize, monkeypatch):
    async def manual_timer(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(Suggester, "run", manual_timer)
    now = [0]

    def clock():
        return (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=now[0])).isoformat()

    with local_client(make_app(settings, clock)) as client:
        yield Session(authorize(client), now)


def batch_calls(provider):
    return [call for call in provider.calls if not call[0].startswith("Suggest exactly one")]


def test_live_intervals_drip_clean_inputs_and_pause(game):
    game.play()
    game.claude.reply = json.dumps([card(title=t) for t in ("Mim", "Rul", "Kiv", "Tes")])
    game.advance(29)
    assert batch_calls(game.claude) == []
    game.put(suggest_interval_s=30)
    game.advance(1)
    assert len(batch_calls(game.claude)) == 1
    assert [c["title"] for c in game.visible()] == ["Mim"]
    game.advance(14)
    assert len(game.visible()) == 1
    game.advance(1)
    assert [c["title"] for c in game.visible()] == ["Mim", "Rul"]
    game.put(drip_interval_s=5)
    game.advance(4)
    assert len(game.visible()) == 2
    game.advance(1)
    game.advance(5)
    assert [c["title"] for c in game.visible()] == ["Mim", "Rul", "Kiv", "Tes"]
    game.advance(60)
    assert len(batch_calls(game.claude)) == 1
    game.put(suggestions_paused=True)
    game.client.post(game.base + "/steer", json={"text": "The orchard glows"}).raise_for_status()
    game.advance(60)
    assert len(batch_calls(game.claude)) == 1
    game.put(suggestions_paused=False)
    game.advance(0)
    assert len(batch_calls(game.claude)) == 2
    assert "The orchard glows" in batch_calls(game.claude)[-1][0]


def test_standing_set_refreshes_on_context_and_aged_speech(game, monkeypatch):
    calls = []

    def generate(prompt, model, cancel, schema):
        if "suggestions" in schema["properties"]:
            return '{"suggestions":[]}'
        calls.append(prompt)
        return json.dumps({"prompt": f"Which path {len(calls)}?", "choices": ["Hop", "Run"]})

    monkeypatch.setattr(game.claude, "generate", generate)

    def current():
        return game.client.get("/api/sessions/current").json()["suggested_set"]

    child = {"X-Dnd-Token": pair_child(game.client.app, game.client, "p1")}
    another = game.base + "/suggested-set/another"
    assert game.client.post(another).status_code == 409
    assert game.client.post(another, headers=child).status_code == 403
    sample = {"prompt": "Which path?", "choices": ["Hop", "Run"]}
    assert game.client.post(game.base + "/action-sets", json=sample).status_code == 409
    game.play()
    assert current() == {"prompt": "Which path 1?", "choices": ["Hop", "Run"]}
    view = game.client.get("/api/child/view", headers=child)
    assert "suggested_set" not in view.json() and "Which path" not in view.text
    for title in ("Nivrel", "Tivrel"):
        game.client.post(game.base + "/state", json={"op": "set_scene", "title": title})
        game.advance(9)
    assert len(calls) == 1
    game.advance(2)
    assert current()["prompt"] == "Which path 2?" and "Tivrel" in calls[-1]
    game.client.post(
        game.base + "/encounter", json={"op": "start", "order": [{"kind": "seat", "id": "p1"}]}
    ).raise_for_status()
    game.advance(20)
    assert current()["prompt"] == "Which path 3?"
    shown = game.client.post(game.base + "/action-sets", json=current()).json()["id"]
    assert game.client.get("/api/child/view", headers=child).json()["action_set"]["id"] == shown
    game.client.post(
        game.base + f"/action-sets/{shown}/resolve", json={"outcome": "They hop."}
    ).raise_for_status()
    game.advance(20)
    assert current()["prompt"] == "Which path 4?"
    game.ai.audio.key = (game.cid, game.sid)
    game.ai.audio.recent.append({"ts": "now", "text": "Find the Rilven"})
    game.advance(59)
    assert len(calls) == 4
    game.advance(2)
    assert current()["prompt"] == "Which path 5?" and "Find the Rilven" in calls[-1]
    game.client.post(another).raise_for_status()
    game.advance(20)
    assert current()["prompt"] == "Which path 6?"
    game.put(suggestions_paused=True)
    assert current() is None
    game.client.post(another)
    game.advance(200)
    assert len(calls) == 6 and current() is None


@pytest.mark.parametrize("change", ["scene", "pause"])
def test_late_standing_set_does_not_return_after_a_change(game, monkeypatch, change):
    started, finish = threading.Event(), threading.Event()
    old = {"prompt": "Stale question?", "choices": ["Hop", "Run"]}

    def generate(prompt, model, cancel, schema):
        started.set()
        finish.wait(5)
        return json.dumps(old)

    monkeypatch.setattr(game.claude, "generate", generate)
    game.client.post(game.base + "/start").raise_for_status()
    try:
        game.client.portal.call(game.ai.tick)
        assert started.wait(2)
        if change == "scene":
            game.client.post(game.base + "/state", json={"op": "set_scene", "title": "Rivlen"})
        else:
            game.put(suggestions_paused=True)
            game.put(suggestions_paused=False)
    finally:
        finish.set()
    game.advance(0)
    assert game.client.get("/api/sessions/current").json()["suggested_set"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"prompt": "", "choices": ["Hop", "Run"]},
        {"prompt": "Go?", "choices": ["Hop", "Run"], "quick": True},
    ],
)
def test_standing_set_accepts_only_a_question_and_choices(game, bad):
    game.claude.reply = json.dumps(bad)
    game.play()
    assert game.client.get("/api/sessions/current").json()["suggested_set"] is None


def test_standing_call_can_run_while_idea_batch_is_busy(game, monkeypatch):
    busy, standing, finish = threading.Event(), threading.Event(), threading.Event()

    def generate(prompt, model, cancel, schema):
        if "suggestions" in schema["properties"]:
            busy.set()
            finish.wait(8)
            return '{"suggestions":[]}'
        standing.set()
        return '{"prompt":"How?","choices":["Hop","Run"]}'

    game.play()
    monkeypatch.setattr(game.claude, "generate", generate)
    game.client.post(game.base + "/suggest-now").raise_for_status()
    try:
        game.client.portal.call(game.ai.tick)
        assert busy.wait(2)
        game.client.post(game.base + "/suggested-set/another").raise_for_status()
        game.now[0] += 20
        game.client.portal.call(game.ai.tick)
        assert standing.wait(2)
    finally:
        finish.set()
    game.advance(0)


def test_model_selection_steer_transcript_and_manual_trigger(game):
    game.play()
    game.put(text_models={"suggest": {"provider": "codex", "model": "gpt-6.2-astra"}})
    text = '& | % ^ "'
    game.client.portal.call(game.client.app.state.audio.recent.append, {"ts": "now", "text": text})
    game.client.post(
        game.base + "/steer", json={"text": "A silver glimfin arrives"}
    ).raise_for_status()
    game.advance(0)
    assert batch_calls(game.claude) == []
    [(prompt, model)] = batch_calls(game.codex)
    assert model == "gpt-6.2-astra"
    for expected in [text, "Yomble orchard", "A silver glimfin arrives"]:
        assert expected in prompt
    game.put(text_models={"suggest": {"provider": "claude", "model": "opus"}})
    game.client.post(game.base + "/suggest-now").raise_for_status()
    game.advance(0)
    assert [m for _, m in batch_calls(game.claude)] == ["opus"]


@pytest.mark.parametrize("route", ["approve", "show"])
def test_buttons_preserve_new_picks_until_confirmed(game, route):
    client = game.client
    client.post(game.base + "/players", json={"label": "Child B"}).raise_for_status()
    a, b = [{"X-Dnd-Token": pair_child(client.app, client, seat)} for seat in ("p1", "p2")]
    game.play()
    wanted = game.offer(card("action_set", "Float?", choices=["Swim", "Fly"]))
    url = game.base + "/action-sets"
    question = {"prompt": "Cross?", "choices": ["Jump", "Climb"]}
    shown = client.post(url, json=question).json()["id"]
    client.post(
        "/api/child/pick", headers=a, json={"action_set_id": shown, "choice_index": 0}
    ).raise_for_status()

    def write(**seen):
        if route == "approve":
            return game.approve(wanted, json={"for_seat": "p2", **seen})
        return client.post(url, json={**question, "for_seat": "p2", **seen})

    before = read_events(client.app, game.cid, game.sid)
    assert game.approve(wanted, json={"for_seat": "p3"}).status_code == 404
    assert write(seen_picks=0).status_code == 422
    assert write(seen_action_set_id=shown).status_code == 422
    for seen_id, count in [(shown, 0), (None, 1)]:
        refused = write(seen_action_set_id=seen_id, seen_picks=count)
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "picks_changed"
    assert client.get("/api/child/view", headers=a).json()["action_set"]["my_pick"] == 0
    assert "Float?" not in client.get("/api/child/view", headers=b).text
    assert game.visible()[0]["id"] == wanted
    assert read_events(client.app, game.cid, game.sid) == before
    write(seen_action_set_id=shown, seen_picks=1).raise_for_status()
    assert client.get("/api/child/view", headers=a).json()["action_set"] is None
    child_set = client.get("/api/child/view", headers=b).json()["action_set"]
    assert child_set["prompt"] == ("Float?" if route == "approve" else "Cross?")
    if route == "approve":
        assert game.visible() == []


def test_dismiss_consumes_the_card_without_showing_it(game):
    game.play()
    wanted = game.offer(card("action_set", "Float?", choices=["Swim", "Fly"]))
    child = {"X-Dnd-Token": pair_child(game.client.app, game.client, "p1")}
    path = game.base + "/suggestions/" + wanted + "/dismiss"
    before = game.client.get("/api/child/view", headers=child).json()
    assert game.client.post(game.base + "/suggestions/sug-999/dismiss").status_code == 404
    assert game.client.post(path, headers=child).status_code == 403
    game.client.post(path).raise_for_status()
    assert game.visible() == []
    assert game.approve(wanted).status_code == 404
    assert read_events(game.client.app, game.cid, game.sid)[-1]["type"] == "suggestion_dismissed"
    after = game.client.get("/api/child/view", headers=child).json()
    assert after == {**before, "version": before["version"] + 1}
    assert "Float?" not in json.dumps(after)


def test_scene_and_actions_only_reach_child_after_parent_approval(game):
    game.play()
    child = {"X-Dnd-Token": pair_child(game.client.app, game.client, "p1")}
    with authed(game.client, game.client.headers["X-Dnd-Token"], ["suggestions"]) as ws:
        scene = game.offer(card(), card("action_set", "Try a move", choices=["Hop", "Hum"]))
        message = ws.receive_json()
        assert message["topic"] == "suggestions"
        assert message["payload"] == {"visible": game.visible()}

    def child_view():
        return game.client.get("/api/child/view", headers=child).json()

    assert "Mimble grove" not in json.dumps(child_view())
    assert game.approve(scene, headers=child).status_code == 403
    game.approve(scene).raise_for_status()
    assert child_view()["scene_title"] == "Mimble grove"
    assert game.approve(scene).status_code == 404
    game.advance(15)
    [actions] = game.visible()
    assert child_view()["action_set"] is None
    game.approve(actions["id"]).raise_for_status()
    assert child_view()["action_set"]["prompt"] == "Try a move"
    assert child_view()["action_set"]["choices"] == ["Hop", "Hum"]
    kinds = [e["type"] for e in read_events(game.client.app, game.cid, game.sid)]
    assert kinds[-6:] == [
        "suggestion_offered",
        "suggestion_approved",
        "scene_set",
        "suggestion_offered",
        "suggestion_approved",
        "action_set_shown",
    ]


def test_expiry_at_two_minutes_after_offer(game):
    game.play()
    wanted = game.offer(card())
    game.advance(119)
    assert [c["id"] for c in game.visible()] == [wanted]
    game.advance(1)
    assert game.visible() == []
    response = game.approve(wanted)
    assert (response.status_code, response.json()["error"]["code"]) == (410, "suggestion_expired")


@pytest.mark.parametrize(
    ("kind", "event"),
    [
        ("activity", "activity_set"),
        ("npc", "npc_added"),
        ("enemy", "enemy_added"),
        ("character", "character_set"),
    ],
)
def test_approval_applies_each_remaining_kind(game, kind, event):
    fields = {"seat": "p1"} if kind == "character" else {}
    if kind != "character":
        game.play()
    wanted = game.offer(card(kind, "Wompli", **fields))
    game.approve(wanted).raise_for_status()
    events = read_events(game.client.app, game.cid, game.sid)
    assert [e["type"] for e in events[-2:]] == ["suggestion_approved", event]
    assert "Wompli" in events[-1]["data"].values()


@pytest.mark.parametrize(
    "reply",
    [
        "bad output",
        "[]",
        json.dumps([card("unlisted")]),
        json.dumps([card("character", seat="p1")]),
    ],
)
def test_invalid_reply_dropped_with_notice(game, reply):
    game.play()
    game.claude.reply = reply
    with authed(game.client, game.client.headers["X-Dnd-Token"], ["notices"]) as ws:
        game.client.post(game.base + "/suggest-now").raise_for_status()
        game.advance(0)
        msg = ws.receive_json()
        assert msg["topic"] == "notices"
        assert msg["payload"]["message"] == "No ideas came through. Try asking for an idea again."
        assert (msg["payload"]["source"], msg["payload"]["level"]) == ("text", "warn")
    assert game.visible() == []


@pytest.mark.parametrize("failure", [False, True])
def test_partial_batch_is_quiet_and_failed_call_warns_once(game, monkeypatch, failure):
    game.play()
    game.put(suggestions_per_call=4)
    messages = []
    monkeypatch.setattr(game.ai, "notice", messages.append)
    game.claude.reply = json.dumps([card(title=t) for t in ("Zim", "Lir", "Vem")] + [card("bad")])
    if failure:

        def unavailable(*args):
            raise RuntimeError("unavailable")

        monkeypatch.setattr(game.claude, "generate", unavailable)
    game.client.post(game.base + "/suggest-now").raise_for_status()
    if failure:
        with pytest.raises(RuntimeError, match="unavailable"):
            game.advance(0)
    for delay in (0, 15, 15):
        game.advance(delay)
    if failure:
        assert messages == [(game.cid, game.sid)]
        assert game.visible() == []
    else:
        assert messages == []
        assert [c["title"] for c in game.visible()] == ["Zim", "Lir", "Vem"]


@pytest.mark.parametrize(
    "bad",
    [
        card("unknown"),
        card("scene", choices=["Hop", "Hum"]),
        card("scene", seat="p1"),
        card("action_set", choices=["Solo"]),
        card("action_set"),
        card("npc", " "),
        card("scene", extra="unused"),
        card("scene", detail=17),
    ],
)
def test_strict_optional_fields_and_plain_text_fallback(bad):
    state = GameState(status="playing")
    good = card()
    raw = "Here is the batch: " + json.dumps({"suggestions": [bad, good]})
    assert parse_batch(raw, 4, state) == ([good], True)


def test_background_steer_wakes_without_waiting_for_interval(client):
    _, sid = open_session(client, players=("Child A",))
    fake = client.app.state.suggester.providers["claude"]
    fake.reply = json.dumps([card("character", "Jompli", seat="p1")])
    client.post(f"/api/sessions/{sid}/steer", json={"text": "Name the helper"}).raise_for_status()
    deadline = time.monotonic() + 5
    while not (cards := client.get("/api/sessions/current").json()["suggestions"]):
        assert time.monotonic() < deadline, "steer did not wake the suggester"
        time.sleep(0.02)
    assert [c["title"] for c in cards] == ["Jompli"]


def test_expiry_checked_inside_approval_before_timer_prunes(game):
    game.play()
    wanted = game.offer(card())
    game.now[0] += 120
    response = game.approve(wanted)
    assert (response.status_code, response.json()["error"]["code"]) == (410, "suggestion_expired")


def test_late_reply_after_pause_is_discarded(game):
    game.play()
    started, finish = threading.Event(), threading.Event()

    class Delayed:
        def generate(self, prompt, model, cancel, schema):
            started.set()
            assert finish.wait(5)
            assert cancel.is_set()
            return json.dumps([card(title="Old batch")])

    game.ai.providers["claude"] = Delayed()
    game.client.post(game.base + "/suggest-now").raise_for_status()
    try:
        game.client.portal.call(game.ai.tick)
        assert started.wait(3)
        game.put(suggestions_paused=True)
        game.put(suggestions_paused=False)
    finally:
        finish.set()
    game.advance(0)
    assert game.visible() == []


def test_lobby_offer_invalid_after_start_and_invalid_seat_dropped(game):
    wanted = game.offer(card("character", "Rimpli", seat="p1"))
    game.client.post(game.base + "/start").raise_for_status()
    assert game.approve(wanted).status_code == 409
    game.advance(0)
    assert game.visible() == []
    state = GameState(players=[{"seat": "p1"}])
    for invalid in [card("character"), card("character", seat="p2"), card("scene")]:
        assert parse_batch(json.dumps([invalid]), 1, state) == ([], True)


def test_count_limits_visible_batch_and_storage(game):
    game.play()
    game.put(suggestions_per_call=1)
    game.offer(card(title="Gim"), card(title="Tiv"))
    game.advance(15)
    assert [c["title"] for c in game.visible()] == ["Gim"]
    assert "up to 1 objects" in batch_calls(game.claude)[0][0]


def test_invalid_outer_shape_and_cast_length():
    state = GameState(status="playing")
    with pytest.raises(ValueError):
        parse_batch('{"suggestions":{}}', 4, state)
    assert parse_batch(json.dumps([card("npc", "x" * 61)]), 4, state) == ([], True)
    fenced = "```json\n" + json.dumps([card()]) + "\n```"
    assert parse_batch(fenced, 4, state) == ([card()], False)


@pytest.mark.parametrize("fenced", [False, True])
def test_backticks_in_suggestion_detail_survive_json_parsing(fenced):
    expected = card(detail="Say ``` to wake the glimfin")
    raw = json.dumps({"suggestions": [expected]})
    if fenced:
        raw = "A batch for [today]:\n```json\n" + raw + "\n```\nEnd."
    assert parse_batch(raw, 4, GameState(status="playing")) == ([expected], False)


def test_open_json_fence_requires_closing_fence():
    raw = "```json\n" + json.dumps([card()])
    with pytest.raises(ValueError, match="unclosed"):
        parse_batch(raw, 4, GameState(status="playing"))
