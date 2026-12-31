"""Parent-controlled campaign shelf, cross-session files and queue ordering."""

import asyncio
import json
from pathlib import Path

import pytest

from dnd.ai.image_jobs import _Job
from dnd.ai.providers import FakeImageProvider
from dnd.game.events import Event
from dnd.game.state import GameState, apply
from helpers import VALID_OPTIONS, append_event, open_session, pair_child, read_events


def test_campaign_shelf_through_two_sessions(client):
    cid, sid = open_session(client, players=("Child A",))
    app = client.app
    jobs = app.state.image_jobs
    jobs.provider = FakeImageProvider(size=(64, 64))
    base = f"/api/campaigns/{cid}/shelf"
    session = f"/api/sessions/{sid}"
    headers = {"X-Dnd-Token": pair_child(app, client, "p1")}

    def current():
        return client.get("/api/child/view", headers=headers).json()["main_image_url"]

    def listing():
        response = client.get(base)
        response.raise_for_status()
        return response.json()

    titles = ["Vimble", "Nuvrel", "Pevrin"]
    result = client.post(base + "/pregenerate", json={"titles": titles})
    assert result.status_code == 202
    job_ids = result.json()["job_ids"]
    assert len(set(job_ids)) == 3
    client.portal.call(jobs.wait_idle)
    assert all(any(title in prompt for prompt in jobs.provider.prompts) for title in titles)
    pending = client.get("/api/sessions/current").json()["state"]["pending_images"]
    assert sorted(p["title"] for p in pending) == sorted(titles)
    images = {p["title"]: p["image_id"] for p in pending}
    keep, reject, later = (images[title] for title in titles)
    assert listing() == []
    for image in images.values():
        for location in (sid, "shelf"):
            assert (
                client.get(f"/api/files/{cid}/{location}/{image}", headers=headers).status_code
                == 403
            )
        assert client.get(f"/api/files/{cid}/{sid}/{image}").content.startswith(b"\xff\xd8")
    assert client.post(session + f"/images/{keep}/approve").status_code == 409
    assert client.post(session + f"/images/{reject}/reject").status_code == 409
    for suffix in ("approve", "reject"):
        assert client.post(base + f"/{keep}/{suffix}", headers=headers).status_code == 403
    assert client.get(base, headers=headers).status_code == 403
    assert (
        client.post(base + "/pregenerate", headers=headers, json={"titles": titles}).status_code
        == 403
    )
    assert client.post(base + f"/{keep}/approve").json() == {"ok": True}
    assert current() is None
    assert client.post(base + f"/{reject}/reject").json() == {"ok": True}
    assert client.get(f"/api/files/{cid}/{sid}/{reject}").status_code == 404
    assert client.post(base + f"/{later}/approve").status_code == 200
    assert client.post(session + f"/shelf/{keep}/show").status_code == 409
    client.post(session + "/start").raise_for_status()
    assert client.post(session + f"/shelf/{reject}/show").status_code == 404
    assert client.post(session + f"/shelf/{keep}/show", headers=headers).status_code == 403
    assert client.get(f"/api/files/{cid}/shelf/{keep}", headers=headers).status_code == 403

    client.post(session + "/state", json={"op": "set_scene", "title": "Rilvor"}).raise_for_status()
    client.post(session + "/images/request").raise_for_status()
    client.portal.call(jobs.wait_idle)
    scene = client.get("/api/sessions/current").json()["state"]["pending_images"][0]["image_id"]
    client.post(session + "/state", json={"op": "set_scene", "title": "Renvor"}).raise_for_status()
    assert client.post(base + f"/{scene}/approve").status_code == 409
    assert client.post(base + f"/{scene}/reject").status_code == 409
    client.post(session + f"/images/{scene}/approve").raise_for_status()
    rows = listing()
    assert {r["shelf_id"]: r["title"] for r in rows} == {
        keep: "Vimble",
        later: "Pevrin",
        scene: "Rilvor",
    }
    paths = app.state.engine.paths
    for row in rows:
        image = row["shelf_id"]
        assert row["url"] == f"/api/files/{cid}/shelf/{image}"
        assert json.loads(paths.shelf_file(cid, image, metadata=True).read_text()) == {
            "shelf_id": image,
            "title": row["title"],
            "created_at": row["created_at"],
        }
        assert client.get(row["url"]).content == paths.image_file(cid, sid, image).read_bytes()
    assert current().endswith(scene)
    before = len(jobs.provider.prompts)
    client.post(session + f"/shelf/{keep}/show").raise_for_status()
    assert current() == f"/api/files/{cid}/shelf/{keep}"
    assert client.get(current(), headers=headers).status_code == 200
    assert client.get(f"/api/files/{cid}/shelf/{keep}", headers=headers).status_code == 200
    assert client.get(f"/api/files/{cid}/shelf/{scene}", headers=headers).status_code == 403
    assert client.get(f"/api/files/elsewhere/shelf/{keep}", headers=headers).status_code == 403
    assert read_events(app, cid, sid)[-1]["type"] == "shelf_image_shown"
    assert app.state.engine.rebuild_state(cid, sid).main_image_id == keep

    client.post(session + "/end", params={"campaign_id": cid}).raise_for_status()
    # Rebuild the campaign shelf from a closed session's original log and JPEGs,
    # as on first startup with campaigns created before shelves were introduced.
    paths.shelf_file(cid, scene, metadata=True).unlink()
    paths.shelf_file(cid, scene).unlink()
    assert app.state.engine.recover_open_sessions() == []
    assert listing() == rows
    new = client.post(
        f"/api/campaigns/{cid}/sessions", json={"name": "Next", "options": VALID_OPTIONS}
    )
    new.raise_for_status()
    sid2 = new.json()["id"]
    assert sid2 != sid and listing() == rows
    session2 = f"/api/sessions/{sid2}"
    client.post(session2 + "/players", json={"label": "Child B"}).raise_for_status()
    client.post(session2 + "/start").raise_for_status()
    headers = {"X-Dnd-Token": pair_child(app, client, "p1")}
    assert current() is None
    assert client.get(f"/api/files/{cid}/shelf/{keep}", headers=headers).status_code == 403
    # A shelf JPEG may also be this child's session avatar. The shelf endpoint
    # still requires an explicit decision to show the picture as the main scene.
    client.post(
        session2 + "/players/p1/character", json={"character_name": "Zimvrel"}
    ).raise_for_status()
    append_event(
        client,
        cid,
        sid2,
        "avatar_approved",
        {"seat": "p1", "character_id": "zimvrel", "image_id": keep},
    )
    assert client.get("/api/child/view", headers=headers).json()["me"]["avatar_url"].endswith(keep)
    assert client.get(f"/api/files/{cid}/shelf/{keep}", headers=headers).status_code == 403
    client.post(session2 + f"/shelf/{scene}/show").raise_for_status()
    assert (
        client.get(current(), headers=headers).content
        == paths.image_file(cid, sid, scene).read_bytes()
    )
    assert (
        client.get(f"/api/files/{cid}/{sid2}/{scene}").content
        == paths.image_file(cid, sid, scene).read_bytes()
    )
    assert len(jobs.provider.prompts) == before


def test_keep_scene_for_later_preserves_both_child_screens(client):
    cid, sid = open_session(client, players=("Child A", "Child B"))
    session = f"/api/sessions/{sid}"
    app = client.app
    jobs = app.state.image_jobs
    jobs.provider = FakeImageProvider(size=(64, 64))
    children = [{"X-Dnd-Token": pair_child(app, client, seat)} for seat in ("p1", "p2")]
    client.post(session + "/start").raise_for_status()
    client.post(session + "/state", json={"op": "set_scene", "title": "Rilvor"}).raise_for_status()

    def request():
        client.post(session + "/images/request").raise_for_status()
        client.portal.call(jobs.wait_idle)
        return client.get("/api/sessions/current").json()["state"]["pending_images"][0]["image_id"]

    showing = request()
    client.post(session + f"/images/{showing}/approve").raise_for_status()
    later = request()
    assert later != showing
    views = [client.get("/api/child/view", headers=h).json() for h in children]
    client.post(
        session + f"/images/{later}/approve", json={"keep_for_later": True}
    ).raise_for_status()
    assert client.get("/api/sessions/current").json()["state"]["main_image_id"] == showing
    assert later in [p["shelf_id"] for p in client.get(f"/api/campaigns/{cid}/shelf").json()]
    for child, before in zip(children, views, strict=True):
        after = client.get("/api/child/view", headers=child).json()
        assert after == {**before, "version": before["version"] + 1}
        for location in (sid, "shelf"):
            assert (
                client.get(f"/api/files/{cid}/{location}/{later}", headers=child).status_code == 403
            )
    client.post(session + f"/shelf/{later}/show").raise_for_status()
    for child in children:
        assert client.get(f"/api/files/{cid}/shelf/{later}", headers=child).status_code == 200


@pytest.mark.parametrize("titles", [[], ["Vimble"] * 13, ["  "], ["A" * 81]])
def test_invalid_titles_leave_queue_empty(client, titles):
    cid, sid = open_session(client)
    before = read_events(client.app, cid, sid)
    assert (
        client.post(f"/api/campaigns/{cid}/shelf/pregenerate", json={"titles": titles}).status_code
        == 422
    )
    assert read_events(client.app, cid, sid) == before


def test_live_picture_precedes_waiting_shelf_jobs(client):
    cid, sid = open_session(client, players=("Child A",))
    jobs = client.app.state.image_jobs
    jobs._concurrency = 1
    fake = FakeImageProvider(behaviour="block", size=(32, 32))
    jobs.provider = fake
    client.post(f"/api/sessions/{sid}/start").raise_for_status()
    base = f"/api/campaigns/{cid}/shelf/pregenerate"
    client.post(
        f"/api/sessions/{sid}/players/p1/character", json={"character_name": "Pevrin"}
    ).raise_for_status()
    titles = [f"Kivrel {letter}" for letter in "ABCDEFGHIJKL"]
    try:
        client.post(base, json={"titles": titles}).raise_for_status()
        assert fake.started.acquire(timeout=5)
        assert client.post(base, json={"titles": titles}).status_code == 409
        assert client.post(base, json={"titles": ["Omlen"]}).status_code == 409
        client.post(f"/api/sessions/{sid}/images/request").raise_for_status()
        client.post(f"/api/sessions/{sid}/players/p1/avatar").raise_for_status()
    finally:
        fake.release.set()
    client.portal.call(jobs.wait_idle)
    assert len(fake.prompts) == 14
    assert titles[0] in fake.prompts[0]
    assert all(title not in fake.prompts[1] for title in titles)
    assert "Pevrin" in fake.prompts[2]
    assert all(title in prompt for title, prompt in zip(titles[1:], fake.prompts[3:], strict=True))
    assert client.post(base, json={"titles": ["New"]}).status_code == 409
    pending = client.get("/api/sessions/current").json()["state"]["pending_images"]
    image = next(p["image_id"] for p in pending if p.get("title") == "Kivrel A")
    client.post(f"/api/campaigns/{cid}/shelf/{image}/reject").raise_for_status()
    client.post(base, json={"titles": ["Nimblen"]}).raise_for_status()
    client.portal.call(jobs.wait_idle)
    state = client.app.state.engine.peek_state(cid, sid)
    pending_files = [
        client.app.state.engine.paths.image_file(cid, sid, p["image_id"])
        for p in state.pending_images
        if p["purpose"] == "shelf"
    ]
    assert len(pending_files) == 12 and all(path.is_file() for path in pending_files)
    client.post(f"/api/sessions/{sid}/end", params={"campaign_id": cid}).raise_for_status()
    assert all(not path.exists() for path in pending_files)


def test_shelf_batch_limits_and_campaign_binding(client):
    cid, sid = open_session(client, players=("Child A",))
    jobs = client.app.state.image_jobs
    fake = FakeImageProvider(behaviour="block", size=(32, 32))
    jobs.provider = fake
    base = f"/api/campaigns/{cid}/shelf"
    titles = [f"Kivrel {i}" for i in range(12)]
    try:
        wrong = client.post("/api/campaigns/nuvrel/shelf/pregenerate", json={"titles": ["Vimble"]})
        assert wrong.status_code == 409
        result = client.post(base + "/pregenerate", json={"titles": titles})
        assert result.status_code == 202 and len(result.json()["job_ids"]) == 12
        events = read_events(client.app, cid, sid)
        assert client.post(base + "/pregenerate", json={"titles": ["Vimble"]}).status_code == 409
        assert read_events(client.app, cid, sid) == events
    finally:
        fake.release.set()
    client.portal.call(jobs.wait_idle)
    client.portal.call(jobs.shutdown)
    assert client.post(base + "/pregenerate", json={"titles": ["Vimble"]}).status_code == 503


@pytest.mark.parametrize(
    "status, image", [("lobby", "img-aaaaaaaaaaaa.jpg"), ("playing", "unlisted")]
)
def test_fold_ignores_shelf_show_outside_play_or_with_malformed_id(status, image):
    state = GameState(status=status)
    result = apply(state, Event(1, "now", "shelf_image_shown", {"shelf_id": image}))
    assert result.main_image_id is None and not result.main_from_shelf


def test_durable_jobs_run_if_a_later_batch_append_fails(client, monkeypatch):
    cid, sid = open_session(client)
    engine = client.app.state.engine
    jobs = client.app.state.image_jobs
    jobs.provider = FakeImageProvider(size=(32, 32))
    persist = engine._persist

    def fail_second(key, event, changes, new_state):
        if event.type == "image_requested" and event.data["title"] == "Pevrin":
            raise OSError("interrupted shelf batch")
        persist(key, event, changes, new_state)

    monkeypatch.setattr(engine, "_persist", fail_second)
    with pytest.raises(OSError, match="interrupted shelf batch"):
        client.post(
            f"/api/campaigns/{cid}/shelf/pregenerate", json={"titles": ["Nuvrel", "Pevrin"]}
        )
    client.portal.call(jobs.wait_idle)
    state = engine.rebuild_state(cid, sid)
    assert state.open_jobs == []
    assert [p["title"] for p in state.pending_images] == ["Nuvrel"]


def test_shelf_reserves_room_when_live_jobs_are_already_running(client):
    cid, sid = open_session(client, players=("Child A",))
    jobs = client.app.state.image_jobs
    jobs.max_open = 4
    fake = FakeImageProvider(behaviour="block", size=(32, 32))
    jobs.provider = fake
    client.post(f"/api/sessions/{sid}/start").raise_for_status()
    base = f"/api/campaigns/{cid}/shelf/pregenerate"
    try:
        client.post(f"/api/sessions/{sid}/images/request").raise_for_status()
        assert client.post(base, json={"titles": ["Vimble", "Pevrin"]}).status_code == 409
        assert client.post(base, json={"titles": ["Nuvrel"]}).status_code == 202
    finally:
        fake.release.set()
    client.portal.call(jobs.wait_idle)


def test_slot_waiters_complete_on_a_second_event_loop(client):
    queue = client.app.state.image_jobs
    queue._concurrency = 1

    async def exercise():
        first = _Job("vimble", "session-001", "job-1", "")
        second = _Job("vimble", "session-001", "job-2", "")
        entered = []

        async def use_second():
            async with queue._slot(second):
                entered.append("second")

        async with queue._slot(first):
            task = asyncio.create_task(use_second())
            await asyncio.sleep(0)
            assert not task.done()
            entered.append("first")
        await asyncio.wait_for(task, timeout=2)
        assert entered == ["first", "second"]

    asyncio.run(exercise())
    asyncio.run(exercise())


def test_open_session_restores_interrupted_shelf_approval(client):
    cid, sid = open_session(client, players=("Child A",))
    engine = client.app.state.engine
    jobs = client.app.state.image_jobs
    jobs.provider = FakeImageProvider(size=(32, 32))
    base = f"/api/sessions/{sid}"
    client.post(base + "/start").raise_for_status()
    client.post(base + "/state", json={"op": "set_scene", "title": "Rilvor"}).raise_for_status()
    client.post(base + "/images/request").raise_for_status()
    client.portal.call(jobs.wait_idle)
    image = engine.peek_state(cid, sid).pending_images[0]["image_id"]
    client.post(base + f"/images/{image}/approve").raise_for_status()
    shelf = f"/api/campaigns/{cid}/shelf"
    original = client.get(shelf).json()
    assert [entry["title"] for entry in original] == ["Rilvor"]
    engine.paths.shelf_file(cid, image, metadata=True).unlink()
    engine.paths.shelf_file(cid, image).unlink()
    engine.forget(cid, sid)
    assert engine.recover_open_sessions() == [(cid, sid)]
    assert client.get(shelf).json() == original
    assert (
        engine.paths.shelf_file(cid, image).read_bytes()
        == engine.paths.image_file(cid, sid, image).read_bytes()
    )


def test_locked_pending_picture_does_not_block_session_end(client, monkeypatch, caplog):
    cid, sid = open_session(client, players=("Child A",))
    app = client.app
    jobs = app.state.image_jobs
    jobs.provider = FakeImageProvider(size=(32, 32))
    shelf = f"/api/campaigns/{cid}/shelf"
    client.post(shelf + "/pregenerate", json={"titles": ["Pevrin", "Kivrel"]}).raise_for_status()
    client.portal.call(jobs.wait_idle)
    paths = app.state.engine.paths
    images = list(paths.images_dir(cid, sid).glob("img-*.jpg"))
    assert len(images) == 2
    locked = []
    unlink = Path.unlink

    def fail_first_image(path, *args, **kwargs):
        if path in images and (not locked or path == locked[0]):
            if not locked:
                locked.append(path)
            raise PermissionError("picture in use")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_first_image)
        client.post(f"/api/sessions/{sid}/end", params={"campaign_id": cid}).raise_for_status()
    assert read_events(app, cid, sid)[-1]["type"] == "session_ended"
    assert [path for path in images if path.exists()] == locked
    image = locked[0].name
    assert image in caplog.text
    assert app.state.engine.recover_open_sessions() == []
    assert client.get(shelf).json() == []
    new = client.post(
        f"/api/campaigns/{cid}/sessions", json={"name": "Next", "options": VALID_OPTIONS}
    )
    new.raise_for_status()
    sid2 = new.json()["id"]
    client.post(f"/api/sessions/{sid2}/players", json={"label": "Child B"}).raise_for_status()
    headers = {"X-Dnd-Token": pair_child(app, client, "p1")}
    assert client.get("/api/child/view", headers=headers).json()["main_image_url"] is None
    for location in (sid, sid2, "shelf"):
        response = client.get(f"/api/files/{cid}/{location}/{image}", headers=headers)
        assert response.status_code == 403
