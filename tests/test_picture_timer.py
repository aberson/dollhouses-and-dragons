"""Timer decisions under the same session lock as manual picture requests."""

import pytest

from helpers import VALID_OPTIONS, FakeMonotonic, open_session
from test_image_jobs import _state, _wait_idle
from test_image_jobs import app as app
from test_image_jobs import now as now
from test_image_jobs import parent as parent
from test_image_jobs import provider as provider


@pytest.fixture
def pacing(app, parent):
    cid, sid = open_session(
        parent, options={**VALID_OPTIONS, "picture_interval_s": 5}, players=("Child A",)
    )
    queue = app.state.image_jobs
    clock = FakeMonotonic()
    queue.timer_clock = clock

    def tick(seconds, wait=True):
        clock.value += seconds
        parent.portal.call(queue.tick)
        if wait:
            _wait_idle(parent, app)

    return cid, sid, queue, tick


def test_timer_starts_only_when_playing(pacing, parent):
    _, sid, queue, tick = pacing
    tick(0)
    tick(30)
    assert queue.provider.prompts == []
    parent.post(f"/api/sessions/{sid}/start").raise_for_status()
    parent.put("/api/settings", json={"pictures_paused": False}).raise_for_status()
    parent.post(f"/api/sessions/{sid}/state", json={"op": "set_scene", "title": "Vimrel"})
    tick(0)
    tick(29)
    assert queue.provider.prompts == []
    parent.put(
        "/api/settings", json={"picture_style": "Soft pastels", "picture_rule_no_words": False}
    ).raise_for_status()
    tick(1)
    assert len(queue.provider.prompts) == 1
    prompt = queue.provider.prompts[0]
    assert '"Soft pastels"' in prompt
    assert "Nothing scary, violent, gloomy or sad; any creature looks silly and kind." in prompt
    assert "No words, letters or numbers" not in prompt
    pending = _state(parent)["pending_images"][0]
    assert pending["origin"] == "timer"
    assert "description" not in pending


def test_manual_default_and_timer_guards(pacing, parent):
    cid, sid, queue, tick = pacing
    base = f"/api/sessions/{sid}"
    parent.post(base + "/start").raise_for_status()
    tick(0)
    parent.post(base + "/state", json={"op": "set_scene", "title": "Tovrel"}).raise_for_status()
    tick(300)
    assert queue.provider.prompts == []
    parent.put("/api/settings", json={"pictures_paused": False}).raise_for_status()
    parent.post(
        base + "/encounter", json={"op": "start", "order": [{"kind": "seat", "id": "p1"}]}
    ).raise_for_status()
    tick(300)
    assert queue.provider.prompts == []
    parent.post(base + "/encounter", json={"op": "end"}).raise_for_status()
    tick(30)
    assert len(queue.provider.prompts) == 1
    from helpers import append_event

    append_event(parent, cid, sid, "session_ended")
    new = parent.post(
        f"/api/campaigns/{cid}/sessions", json={"name": "Next", "options": VALID_OPTIONS}
    ).json()["id"]
    base = f"/api/sessions/{new}"
    parent.post(base + "/players", json={"label": "Child A"}).raise_for_status()
    parent.post(base + "/start").raise_for_status()
    assert parent.get("/api/settings").json()["values"]["pictures_paused"] is True
    tick(0)
    parent.post(base + "/state", json={"op": "set_scene", "title": "Zivra"}).raise_for_status()
    tick(900)
    assert len(queue.provider.prompts) == 1


def test_enabled_timer_requires_a_scene(pacing, parent):
    _, sid, queue, tick = pacing
    base = f"/api/sessions/{sid}"
    parent.post(base + "/start").raise_for_status()
    tick(0)
    parent.put("/api/settings", json={"pictures_paused": False}).raise_for_status()
    tick(900)
    assert not queue.provider.prompts
    parent.put("/api/settings", json={"pictures_paused": True}).raise_for_status()
    parent.post(base + "/state", json={"op": "set_scene", "title": "Vorlin"}).raise_for_status()
    tick(900)
    assert not queue.provider.prompts


def test_picture_interval_limits_and_scope(pacing, app, parent):
    from helpers import append_event

    cid, sid, _, _ = pacing
    values = parent.get("/api/settings").json()["values"]
    assert {k: values[k] for k in ("picture_interval_s", "pictures_paused", "mic_paused")} == {
        "picture_interval_s": 30,
        "pictures_paused": True,
        "mic_paused": False,
    }
    for invalid in (29, 901):
        res = parent.put("/api/settings", json={"picture_interval_s": invalid})
        assert (res.status_code, res.json()["error"]["code"]) == (422, "out_of_range")
    assert (
        parent.put("/api/settings", json={"picture_interval_s": 70}).json()["values"][
            "picture_interval_s"
        ]
        == 70
    )
    assert parent.get("/api/settings").json()["values"]["picture_interval_s"] == 70
    append_event(parent, cid, sid, "session_ended", {})
    response = parent.put("/api/settings", json={"picture_interval_s": 90})
    assert (response.status_code, response.json()["error"]["code"]) == (409, "no_open_session")
    pause = parent.put("/api/settings", json={"pictures_paused": False})
    assert (pause.status_code, pause.json()["error"]["code"]) == (409, "no_open_session")
    parent.post(
        f"/api/campaigns/{cid}/sessions",
        json={"name": "Next", "options": {**VALID_OPTIONS, "picture_interval_s": 5000}},
    ).raise_for_status()
    assert parent.get("/api/settings").json()["values"]["picture_interval_s"] == 900


@pytest.mark.parametrize("changed", ["character", "scene", "activity", "npc", "enemy"])
def test_each_subject_change_waits_a_full_interval_then_requests_once(pacing, parent, changed):
    _, sid, queue, tick = pacing
    parent.put(
        "/api/settings", json={"picture_interval_s": 60, "pictures_paused": False}
    ).raise_for_status()
    parent.post(f"/api/sessions/{sid}/start").raise_for_status()
    parent.post(f"/api/sessions/{sid}/state", json={"op": "set_scene", "title": "Vimrel"})
    tick(0)
    tick(59)
    assert len(queue.provider.prompts) == 0
    parent.put("/api/settings", json={"picture_style": "Soft pastels"}).raise_for_status()
    tick(1)
    assert len(queue.provider.prompts) == 1
    assert '"Soft pastels"' in queue.provider.prompts[0]
    if changed == "character":
        parent.post(
            f"/api/sessions/{sid}/players/p1/character", json={"character_name": "Brumplefin"}
        ).raise_for_status()
    else:
        op, field = {
            "scene": ("set_scene", "title"),
            "activity": ("set_activity", "title"),
            "npc": ("add_npc", "name"),
            "enemy": ("add_enemy", "name"),
        }[changed]
        parent.post(
            f"/api/sessions/{sid}/state", json={"op": op, field: "Zelmip"}
        ).raise_for_status()
    tick(59)
    assert len(queue.provider.prompts) == 1
    tick(1)
    assert len(queue.provider.prompts) == 2
    tick(60)
    assert len(queue.provider.prompts) == 2


def test_timer_honors_pause_capacity_and_already_open_scene(pacing, parent):
    _, sid, queue, tick = pacing
    parent.post(f"/api/sessions/{sid}/start").raise_for_status()
    tick(0)
    parent.put("/api/settings", json={"pictures_paused": True}).raise_for_status()
    tick(30)
    assert len(queue.provider.prompts) == 0
    parent.put("/api/settings", json={"pictures_paused": False}).raise_for_status()
    parent.post(f"/api/sessions/{sid}/state", json={"op": "set_scene", "title": "Vimrel"})
    queue.max_open = 0
    tick(30)
    assert len(queue.provider.prompts) == 0
    queue.max_open = 24
    queue.provider.behaviour = "block"
    tick(30, wait=False)
    try:
        assert len(_state(parent)["open_jobs"]) == 1
        parent.post(
            f"/api/sessions/{sid}/state", json={"op": "set_scene", "title": "Clovven"}
        ).raise_for_status()
        tick(30, wait=False)
        assert len(_state(parent)["open_jobs"]) == 1
    finally:
        queue.provider.release.set()
