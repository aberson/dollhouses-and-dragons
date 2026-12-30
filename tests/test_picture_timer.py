"""Timer decisions under the same session lock as manual picture requests."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from helpers import VALID_OPTIONS, FakeMonotonic, open_session
from test_image_jobs import _state, _wait_idle
from test_image_jobs import app as app
from test_image_jobs import now as now
from test_image_jobs import parent as parent
from test_image_jobs import provider as provider


def test_timer_uses_session_interval_and_skips_paused_unchanged_or_open(
    app: FastAPI, parent: TestClient
) -> None:
    _, sid = open_session(
        parent, options={**VALID_OPTIONS, "picture_interval_s": 5}, players=("Child A",)
    )
    assert parent.get("/api/settings").json()["values"] == {
        "picture_interval_s": 30,
        "pictures_paused": False,
    }
    for invalid in (29, 901):
        res = parent.put("/api/settings", json={"picture_interval_s": invalid})
        assert res.status_code == 422 and res.json()["error"]["code"] == "out_of_range"
    assert parent.portal is not None
    clock = FakeMonotonic()
    queue = app.state.image_jobs
    queue.timer_clock = clock

    def tick(seconds: int) -> None:
        clock.value += seconds
        parent.portal.call(queue.tick)

    tick(0)
    tick(30)
    assert queue.provider.prompts == []
    parent.post(f"/api/sessions/{sid}/start").raise_for_status()
    tick(0)
    tick(29)
    _wait_idle(parent, app)
    assert queue.provider.prompts == []
    tick(1)
    _wait_idle(parent, app)
    tick(30)
    _wait_idle(parent, app)
    assert len(queue.provider.prompts) == 1
    parent.put("/api/settings", json={"pictures_paused": True}).raise_for_status()
    route = f"/api/sessions/{sid}/state"
    parent.post(
        route, json={"op": "set_scene", "title": "Grivven", "detail": ""}
    ).raise_for_status()
    tick(30)
    _wait_idle(parent, app)
    assert len(queue.provider.prompts) == 1
    parent.put("/api/settings", json={"pictures_paused": False}).raise_for_status()
    queue.max_open = 0
    tick(0)
    _wait_idle(parent, app)
    assert len(queue.provider.prompts) == 1
    queue.max_open = 24
    queue.provider.behaviour = "block"
    tick(30)
    assert len(_state(parent)["open_jobs"]) == 1
    parent.post(
        route, json={"op": "set_scene", "title": "Clovven", "detail": ""}
    ).raise_for_status()
    tick(30)
    assert len(_state(parent)["open_jobs"]) == 1
    queue.provider.release.set()
    _wait_idle(parent, app)
    tick(30)
    _wait_idle(parent, app)
    assert len(queue.provider.prompts) == 3
    assert "Clovven" in queue.provider.prompts[-1]
