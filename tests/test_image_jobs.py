"""The picture queue through the FastAPI app: request, background jobs, approve and reject.

Real HTTP through the test client (parent token; child tokens from real pairing) against a
temporary data folder, with the fake picture provider; one test runs the Codex adapter against a
stand-in tool to prove a server shutdown kills a running job's whole process tree.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from dnd.ai.codex_cli import CodexImageProvider
from dnd.ai.image_jobs import (
    JOB_MARKER_NAME,
    is_job_dir,
    job_run_dir,
    make_job_dir,
    remove_job_dir,
    startup_cleanup,
)
from dnd.ai.providers import FakeImageProvider
from dnd.config import (
    IMAGE_JOB_CONCURRENCY,
    MAX_OPEN_IMAGE_JOBS,
    SCENE_IMAGE_MAX_EDGE,
    Settings,
)
from dnd.core.auth import TOKEN_HEADER, TokenScope, issue_token
from dnd.core.errors import InvalidIdError
from dnd.core.pairing import PairRateLimiter
from dnd.db import connect
from dnd.storage.images import STAGING_PREFIX, STAGING_SUFFIX
from dnd.storage.paths import IMAGE_ID_RE, DataPaths
from dnd.ws.topics import Topic
from fake_tools import force_kill, make_tool, read_pids, tree_tool_body, wait_dead
from helpers import (
    EIGHT_PLAYERS,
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
VIEW = "/api/child/view"
WAIT_S = 20.0


@pytest.fixture
def now() -> FakeNow:
    return FakeNow()


@pytest.fixture
def provider() -> FakeImageProvider:
    return FakeImageProvider()


@pytest.fixture
def app(
    settings: Settings, fake_clock: Callable[[], str], now: FakeNow, provider: FakeImageProvider
) -> FastAPI:
    application = make_app(settings, fake_clock, auth_now=now, image_provider=provider)
    application.state.pair_limiter = PairRateLimiter(clock=FakeMonotonic())
    return application


def _parent_token(app: FastAPI, now: FakeNow) -> str:
    conn = connect(app.state.db_path)
    try:
        return issue_token(conn, TokenScope.parent, now=now()).token
    finally:
        conn.close()


@pytest.fixture
def parent(app: FastAPI, now: FakeNow) -> Iterator[TestClient]:
    with local_client(app, client=LOOPBACK) as test_client:
        test_client.headers[TOKEN_HEADER] = _parent_token(app, now)
        yield test_client


def _start_playing(parent: TestClient) -> tuple[str, str]:
    cid, sid = open_session(parent, players=EIGHT_PLAYERS[:2])
    for seat, name in (("p1", "Captain Pebble"), ("p2", "Lady Fizz")):
        response = parent.post(
            f"/api/sessions/{sid}/players/{seat}/character", json={"character_name": name}
        )
        assert response.status_code == 200, response.text
    assert parent.post(f"/api/sessions/{sid}/start").status_code == 200
    scene = parent.post(
        f"/api/sessions/{sid}/state",
        json={"op": "set_scene", "title": "Moss Meadow", "detail": "Soft hills and a pond"},
    )
    assert scene.status_code == 200, scene.text
    return cid, sid


@pytest.fixture
def session(parent: TestClient) -> tuple[str, str]:
    return _start_playing(parent)


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}, body
    return response.status_code, body["error"]["code"]


def _request(parent: TestClient, sid: str) -> dict[str, Any]:
    response = parent.post(f"/api/sessions/{sid}/images/request")
    assert response.status_code == 202, response.text
    body: dict[str, Any] = response.json()
    return body


def _wait_idle(parent: TestClient, app: FastAPI) -> None:
    assert parent.portal is not None
    queue = app.state.image_jobs
    parent.portal.call(queue.wait_idle)


def _state(parent: TestClient) -> dict[str, Any]:
    response = parent.get("/api/sessions/current")
    assert response.status_code == 200, response.text
    state: dict[str, Any] = response.json()["state"]
    return state


def _images_dir(app: FastAPI, cid: str, sid: str) -> Path:
    path: Path = app.state.engine.paths.images_dir(cid, sid)
    return path


def _work_root(app: FastAPI) -> Path:
    root: Path = app.state.image_jobs.work_root
    return root


def _make_one(parent: TestClient, app: FastAPI, sid: str) -> str:
    _request(parent, sid)
    _wait_idle(parent, app)
    pending = _state(parent)["pending_images"]
    assert pending, "no pending picture"
    image_id: str = pending[-1]["image_id"]
    return image_id


def _subscribe(parent: TestClient, app: FastAPI, *topics: Topic) -> Any:
    assert parent.portal is not None
    hub = app.state.pubsub
    return parent.portal.call(lambda: hub.subscribe(topics))


def _drain(parent: TestClient, sub: Any) -> list[Any]:
    assert parent.portal is not None
    out: list[Any] = []
    while parent.portal.call(sub.qsize):
        out.append(parent.portal.call(sub.get_nowait))
    return out


# --- C6: request, background run, job ids, the queue ------------------------------------------


def test_c6_request_appends_image_requested_and_returns_at_once(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    cid, sid = session
    provider.behaviour = "block"  # the job cannot finish until released
    started = time.monotonic()
    body = _request(parent, sid)
    assert time.monotonic() - started < 5
    assert set(body) == {"job_id", "version"}
    assert body["job_id"] == f"job-{body['version']}"
    requested = [e for e in read_events(app, cid, sid) if e["type"] == "image_requested"]
    assert len(requested) == 1
    assert requested[0]["seq"] == body["version"]
    assert requested[0]["data"]["job_id"] == body["job_id"]
    assert requested[0]["data"]["purpose"] == "scene"
    assert "Moss Meadow" in requested[0]["data"]["prompt"]
    assert requested[0]["data"]["origin"] == "parent"
    state = _state(parent)
    assert state["open_jobs"] == [body["job_id"]]
    assert state["jobs"] == [
        {
            "job_id": body["job_id"],
            "purpose": "scene",
            "seat": None,
            "title": "Moss Meadow",
            "requested_at": requested[0]["ts"],
            "origin": "parent",
        }
    ]
    provider.release.set()
    _wait_idle(parent, app)
    state = _state(parent)
    assert state["open_jobs"] == []
    assert len(state["pending_images"]) == 1


def test_c6_the_job_runs_in_the_background_and_becomes_a_pending_picture(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    job_id = _request(parent, sid)["job_id"]
    _wait_idle(parent, app)
    events = read_events(app, cid, sid)
    ready = [e for e in events if e["type"] == "image_ready"]
    assert len(ready) == 1 and ready[0]["data"]["job_id"] == job_id
    image_id = ready[0]["data"]["image_id"]
    assert IMAGE_ID_RE.fullmatch(image_id)
    assert _state(parent)["pending_images"] == [
        {
            "image_id": image_id,
            "purpose": "scene",
            "seat": None,
            "title": "Moss Meadow",
            "requested_at": next(e["ts"] for e in events if e["type"] == "image_requested"),
            "origin": "parent",
        }
    ]


def test_c5_the_stored_file_is_a_jpeg_at_most_1280px_named_by_its_hash(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    cid, sid = session
    provider.size = (3000, 1700)  # larger than the tool's usual 1536x1024
    image_id = _make_one(parent, app, sid)
    images = _images_dir(app, cid, sid)
    # Only the downscaled file is kept: no source copy, no staging file.
    assert sorted(p.name for p in images.iterdir()) == [image_id]
    data = (images / image_id).read_bytes()
    assert data[:3] == b"\xff\xd8\xff"
    with Image.open(io.BytesIO(data)) as picture:
        assert picture.format == "JPEG"
        assert max(picture.size) == SCENE_IMAGE_MAX_EDGE
        assert picture.size == (1280, 725)
    assert image_id == f"img-{hashlib.sha256(data).hexdigest()[:12]}.jpg"
    # The job folder was removed with its contents.
    assert list(_work_root(app).iterdir()) == []


def test_c5_a_small_picture_is_not_enlarged(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    cid, sid = session
    provider.size = (640, 480)
    image_id = _make_one(parent, app, sid)
    with Image.open(_images_dir(app, cid, sid) / image_id) as picture:
        assert picture.size == (640, 480) and picture.format == "JPEG"


def test_c6_at_most_two_jobs_run_at_once_and_the_queue_is_capped(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    cid, sid = session
    provider.behaviour = "block"
    job_ids = [_request(parent, sid)["job_id"] for _ in range(MAX_OPEN_IMAGE_JOBS)]
    assert len(set(job_ids)) == MAX_OPEN_IMAGE_JOBS
    # Two start; the others wait.
    assert provider.started.acquire(timeout=WAIT_S)
    assert provider.started.acquire(timeout=WAIT_S)
    assert not provider.started.acquire(timeout=0.5)
    assert provider.running == 2
    # One more than the cap is refused with a stable code and appends nothing.
    before = len(read_events(app, cid, sid))
    refused = parent.post(f"/api/sessions/{sid}/images/request")
    assert _err(refused) == (409, "image_queue_full")
    assert len(read_events(app, cid, sid)) == before
    provider.release.set()
    _wait_idle(parent, app)
    assert provider.max_running == 2
    # Every job got its own folder, empty when the provider started.
    folders = [folder for folder, _ in provider.job_dirs]
    assert len(set(folders)) == MAX_OPEN_IMAGE_JOBS
    assert all(empty for _, empty in provider.job_dirs)
    # The provider works in the "run" folder inside a marked job folder under the work folder.
    assert all(folder.name == "run" for folder in folders)
    assert all(folder.parent.parent == _work_root(app) for folder in folders)
    ready = [e["data"]["job_id"] for e in read_events(app, cid, sid) if e["type"] == "image_ready"]
    assert sorted(ready) == sorted(job_ids)
    # With the queue drained a new request is accepted again.
    assert _request(parent, sid)["job_id"]
    _wait_idle(parent, app)


def test_c20_the_open_job_cap_leaves_room_for_shelf_pregeneration(app: FastAPI) -> None:
    # Up to 12 pre-generated shelf pictures plus a scene picture and avatars must fit.
    assert MAX_OPEN_IMAGE_JOBS == 24
    assert IMAGE_JOB_CONCURRENCY == 2  # still two at a time
    assert app.state.image_jobs.max_open == 24


def test_c6_requests_need_a_playing_session_and_a_parent_token(
    app: FastAPI, parent: TestClient, now: FakeNow
) -> None:
    _, sid = open_session(parent, players=EIGHT_PLAYERS[:1])
    assert _err(parent.post(f"/api/sessions/{sid}/images/request")) == (
        409,
        "session_not_playing",
    )
    assert parent.post(f"/api/sessions/{sid}/start").status_code == 200
    child = pair_child(app, parent, "p1", CHILD_A_PEER)
    device = local_client(app, client=CHILD_A_PEER)
    assert _err(device.post(f"/api/sessions/{sid}/images/request")) == (401, "auth_required")
    response = device.post(f"/api/sessions/{sid}/images/request", headers={TOKEN_HEADER: child})
    assert _err(response) == (403, "auth_scope_forbidden")
    assert _err(parent.post("/api/sessions/session-999/images/request")) == (
        409,
        "session_not_open",
    )
    assert _err(parent.post("/api/sessions/nope/images/request")) == (400, "invalid_id")


# --- C7: failures are recorded, noticed, and never crash ----------------------------------------


@pytest.mark.parametrize(
    ("behaviour", "reason"),
    [
        ("fail", "tool_failed"),
        ("timeout", "timeout"),
        ("crash", "error"),
        ("not_a_picture", "bad_picture"),
    ],
)
def test_c7_a_failed_job_appends_image_failed_and_publishes_a_notice(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    provider: FakeImageProvider,
    behaviour: str,
    reason: str,
) -> None:
    cid, sid = session
    sub = _subscribe(parent, app, Topic.notices, Topic.images_pending)
    provider.behaviour = behaviour
    job_id = _request(parent, sid)["job_id"]
    _wait_idle(parent, app)
    failed = [e for e in read_events(app, cid, sid) if e["type"] == "image_failed"]
    assert [e["data"] for e in failed] == [{"job_id": job_id, "reason": reason}]
    messages = _drain(parent, sub)
    notices = [m.payload for m in messages if m.topic == Topic.notices]
    assert len(notices) == 1
    assert notices[0]["source"] == "image" and notices[0]["level"] == "warn"
    assert "could not be made" in notices[0]["message"]
    pending = [m.payload for m in messages if m.topic == Topic.images_pending]
    assert pending == [{"pending": []}]
    state = _state(parent)
    assert state["open_jobs"] == [] and state["pending_images"] == []
    # Nothing was kept from the failed job, and the server still works.
    assert list(_images_dir(app, cid, sid).iterdir()) == []
    assert list(_work_root(app).iterdir()) == []
    provider.behaviour = "ok"
    assert _make_one(parent, app, sid)


def test_c7_a_missing_tool_through_the_real_adapter_is_a_failed_job(
    settings: Settings, fake_clock: Callable[[], str], now: FakeNow
) -> None:
    # The autouse fixture makes the Codex lookup find nothing, as on a host without the tool.
    app = make_app(settings, fake_clock, auth_now=now, image_provider=CodexImageProvider())
    with local_client(app, client=LOOPBACK) as parent:
        parent.headers[TOKEN_HEADER] = _parent_token(app, now)
        cid, sid = _start_playing(parent)
        sub = _subscribe(parent, app, Topic.notices)
        job_id = _request(parent, sid)["job_id"]
        _wait_idle(parent, app)
        failed = [e["data"] for e in read_events(app, cid, sid) if e["type"] == "image_failed"]
        assert failed == [{"job_id": job_id, "reason": "tool_missing"}]
        notices = [m.payload for m in _drain(parent, sub)]
        assert len(notices) == 1 and "not installed" in notices[0]["message"]


def test_c7_the_notice_reaches_a_parent_websocket(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    _, sid = session
    provider.behaviour = "fail"
    token = parent.headers[TOKEN_HEADER]
    headers = {"host": "127.0.0.1:8420", "origin": "http://127.0.0.1:8420"}
    with parent.websocket_connect("/ws", headers=headers) as ws:
        ws.send_json({"type": "auth", "token": token})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "subscribe", "topics": ["notices", "images.pending"]})
        assert ws.receive_json()["type"] == "subscribed"
        _request(parent, sid)
        seen: dict[str, Any] = {}
        while len(seen) < 2:
            message = ws.receive_json()
            if message.get("topic") in ("notices", "images.pending"):
                seen[message["topic"]] = message["payload"]
        assert seen["notices"]["source"] == "image"
        assert seen["images.pending"] == {"pending": []}


def test_c7_results_reach_the_engine_on_the_event_loop_not_from_the_worker_thread(
    app: FastAPI, parent: TestClient, session: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = session
    engine = app.state.engine
    threads: list[str] = []
    real = engine.transact

    async def spy(*args: Any, **kwargs: Any) -> Any:
        threads.append(threading.current_thread().name)
        return await real(*args, **kwargs)

    monkeypatch.setattr(engine, "transact", spy)
    loop_thread: list[str] = []
    assert parent.portal is not None
    parent.portal.call(lambda: loop_thread.append(threading.current_thread().name))
    _make_one(parent, app, sid)
    assert len(threads) >= 2  # the request and the result
    assert set(threads) == set(loop_thread)


def test_c19_the_output_scan_runs_in_the_worker_thread_not_on_the_event_loop(
    settings: Settings,
    fake_clock: Callable[[], str],
    now: FakeNow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import dnd.ai.codex_cli as codex_cli

    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    body = """
        import os, pathlib, sys
        from PIL import Image
        sys.stdin.read()
        args = sys.argv[1:]
        job = pathlib.Path(args[args.index("-C") + 1])
        gen = pathlib.Path(os.environ["CODEX_HOME"]) / "generated_images" / "ig_5"
        gen.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 48), (5, 6, 7)).save(gen / "ig_5.png", format="PNG")
        (job / "picture.png").write_bytes((gen / "ig_5.png").read_bytes())
        print("Generated image saved to " + str(gen / "ig_5.png"))
    """
    tool = make_tool(tmp_path / "tools", "codex-stand-in", body)
    seen: list[tuple[bool, list[Path]]] = []
    real_scan = codex_cli.remove_attributed_copies

    def spy(output: str, digest: str, root: Path) -> list[Path]:
        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        removed = real_scan(output, digest, root)
        seen.append((on_loop, removed))
        return removed

    monkeypatch.setattr(codex_cli, "remove_attributed_copies", spy)
    provider = CodexImageProvider(executable=tool, timeout_s=120)
    app = make_app(settings, fake_clock, auth_now=now, image_provider=provider)
    with local_client(app, client=LOOPBACK) as parent:
        parent.headers[TOKEN_HEADER] = _parent_token(app, now)
        _, sid = _start_playing(parent)
        _request(parent, sid)
        _wait_idle(parent, app)
        assert len(_state(parent)["pending_images"]) == 1
    assert len(seen) == 1
    on_loop, removed = seen[0]
    assert on_loop is False
    assert [p.name for p in removed] == ["ig_5.png"]
    assert not (home / "generated_images" / "ig_5").exists()


def test_c4_a_picture_returned_from_outside_the_job_folder_is_refused(
    app: FastAPI,
    parent: TestClient,
    session: tuple[str, str],
    provider: FakeImageProvider,
    tmp_path: Path,
) -> None:
    cid, sid = session
    provider.behaviour = "outside"
    provider.outside_dir = tmp_path / "outside"
    provider.outside_dir.mkdir()
    job_id = _request(parent, sid)["job_id"]
    _wait_idle(parent, app)
    failed = [e["data"] for e in read_events(app, cid, sid) if e["type"] == "image_failed"]
    assert failed == [{"job_id": job_id, "reason": "no_picture"}]
    assert list(_images_dir(app, cid, sid).iterdir()) == []
    # The outside file was neither read into the session nor deleted by the job.
    outside = [p for p in provider.outside_dir.iterdir() if p.name.endswith("-outside.png")]
    assert len(outside) == 1 and outside[0].is_file()
    assert list(_work_root(app).iterdir()) == []


# --- C8: approve and reject ---------------------------------------------------------------------


def test_c8_approve_makes_the_scene_picture_the_main_picture(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    image_id = _make_one(parent, app, sid)
    sub = _subscribe(parent, app, Topic.images_pending)
    response = parent.post(f"/api/sessions/{sid}/images/{image_id}/approve")
    assert response.status_code == 200, response.text
    version = response.json()["version"]
    last = read_events(app, cid, sid)[-1]
    assert last == {**last, "seq": version, "type": "image_approved"}
    assert last["data"] == {"image_id": image_id}
    state = _state(parent)
    assert state["main_image_id"] == image_id and state["pending_images"] == []
    assert [m.payload for m in _drain(parent, sub)] == [{"pending": []}]
    assert (_images_dir(app, cid, sid) / image_id).is_file()


def test_c8_reject_appends_image_rejected_and_deletes_the_file(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    image_id = _make_one(parent, app, sid)
    path = _images_dir(app, cid, sid) / image_id
    assert path.is_file()
    response = parent.post(f"/api/sessions/{sid}/images/{image_id}/reject")
    assert response.status_code == 200, response.text
    assert read_events(app, cid, sid)[-1]["type"] == "image_rejected"
    assert not path.exists()
    state = _state(parent)
    assert state["pending_images"] == [] and state["main_image_id"] is None


def test_a_rejected_picture_made_again_is_refused_and_leaves_no_file(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    # Identical bytes after a reject: the new result must not become a pending picture whose
    # file the reject deleted (or is about to delete).
    cid, sid = session

    def same_picture(target: Path) -> None:
        Image.new("RGB", (800, 600), (200, 120, 10)).save(target, format="PNG")

    provider.before_return = same_picture
    first = _make_one(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{first}/reject").status_code == 200
    job_id = _request(parent, sid)["job_id"]
    _wait_idle(parent, app)
    failed = [e["data"] for e in read_events(app, cid, sid) if e["type"] == "image_failed"]
    assert failed == [{"job_id": job_id, "reason": "rejected"}]
    assert _state(parent)["pending_images"] == []
    assert list(_images_dir(app, cid, sid).iterdir()) == []


def test_a_reject_racing_a_job_with_the_same_picture_never_leaves_a_pending_picture_without_a_file(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    # The race: the job's store step sees the pending file present (so writes nothing), the
    # reject is recorded and deletes the file, then the job records its result.
    cid, sid = session

    def same_picture(target: Path) -> None:
        Image.new("RGB", (800, 600), (12, 34, 56)).save(target, format="PNG")

    provider.before_return = same_picture
    first = _make_one(parent, app, sid)
    images = _images_dir(app, cid, sid)
    queue = app.state.image_jobs
    real_work = queue._work
    stored = threading.Event()
    go_on = threading.Event()

    def work_then_pause(job: Any) -> str:
        image_id: str = real_work(job)  # the file already exists: nothing new is written
        stored.set()
        assert go_on.wait(WAIT_S)
        return image_id

    queue._work = work_then_pause
    job_id = _request(parent, sid)["job_id"]
    assert stored.wait(WAIT_S)
    assert parent.post(f"/api/sessions/{sid}/images/{first}/reject").status_code == 200
    assert not (images / first).exists()
    go_on.set()
    _wait_idle(parent, app)
    failed = [e["data"] for e in read_events(app, cid, sid) if e["type"] == "image_failed"]
    assert failed == [{"job_id": job_id, "reason": "rejected"}]
    for pending in _state(parent)["pending_images"]:
        assert (images / pending["image_id"]).is_file()
    assert _state(parent)["pending_images"] == []


def test_c8_unknown_twice_and_malformed_ids_are_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    unknown = "img-000000000000.jpg"
    for action in ("approve", "reject"):
        assert _err(parent.post(f"/api/sessions/{sid}/images/{unknown}/{action}")) == (
            409,
            "image_not_pending",
        )
    for bad in ("img-XYZ.jpg", "img-0000000000000.jpg", "IMG-000000000000.JPG", "CON", "x.jpg"):
        assert _err(parent.post(f"/api/sessions/{sid}/images/{bad}/approve")) == (
            400,
            "invalid_id",
        ), bad
    first = _make_one(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{first}/approve").status_code == 200
    for action in ("approve", "reject"):
        assert _err(parent.post(f"/api/sessions/{sid}/images/{first}/{action}")) == (
            409,
            "image_not_pending",
        )
    # Rejecting an approved picture was refused, so its file is still there.
    assert (_images_dir(app, cid, sid) / first).is_file()
    second = _make_one(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{second}/reject").status_code == 200
    for action in ("approve", "reject"):
        assert _err(parent.post(f"/api/sessions/{sid}/images/{second}/{action}")) == (
            409,
            "image_not_pending",
        )
    assert _state(parent)["main_image_id"] == first


def test_c8_a_repeat_of_an_approved_picture_is_not_offered_and_its_file_is_kept(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    cid, sid = session

    def same_picture(target: Path) -> None:
        Image.new("RGB", (800, 600), (10, 120, 200)).save(target, format="PNG")

    provider.before_return = same_picture
    first = _make_one(parent, app, sid)
    assert parent.post(f"/api/sessions/{sid}/images/{first}/approve").status_code == 200
    job_id = _request(parent, sid)["job_id"]
    _wait_idle(parent, app)
    failed = [e["data"] for e in read_events(app, cid, sid) if e["type"] == "image_failed"]
    assert failed == [{"job_id": job_id, "reason": "duplicate"}]
    assert _state(parent)["pending_images"] == []
    assert (_images_dir(app, cid, sid) / first).is_file()


def test_c8_approve_works_on_the_open_session_only(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    _, sid = session
    image_id = _make_one(parent, app, sid)
    assert _err(parent.post(f"/api/sessions/session-999/images/{image_id}/approve")) == (
        409,
        "session_not_open",
    )
    device = local_client(app, client=CHILD_A_PEER)
    assert _err(device.post(f"/api/sessions/{sid}/images/{image_id}/approve")) == (
        401,
        "auth_required",
    )


# --- C10: the child view ------------------------------------------------------------------------


def test_c10_a_pending_picture_is_nowhere_in_the_child_view_until_approved(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    token = pair_child(app, parent, "p1", CHILD_A_PEER)
    device = local_client(app, client=CHILD_A_PEER)
    device.headers[TOKEN_HEADER] = token
    image_id = _make_one(parent, app, sid)
    view = device.get(VIEW)
    assert view.status_code == 200
    assert view.json()["main_image_url"] is None
    assert image_id not in view.text and "pending" not in view.text
    assert parent.post(f"/api/sessions/{sid}/images/{image_id}/approve").status_code == 200
    after = device.get(VIEW).json()
    assert after["main_image_url"] == f"/api/files/{cid}/{sid}/{image_id}"
    # A second picture waiting for approval does not replace or leak into the view.
    second = _make_one(parent, app, sid)
    again = device.get(VIEW)
    assert again.json()["main_image_url"] == f"/api/files/{cid}/{sid}/{image_id}"
    assert second not in again.text
    assert parent.post(f"/api/sessions/{sid}/images/{second}/reject").status_code == 200
    assert device.get(VIEW).json()["main_image_url"] == f"/api/files/{cid}/{sid}/{image_id}"


# --- C13: restart recovery ------------------------------------------------------------------------


def test_c13_an_unfinished_job_fails_on_restart_and_its_leftovers_are_removed(
    settings: Settings, fake_clock: Callable[[], str], now: FakeNow
) -> None:
    app = make_app(settings, fake_clock, auth_now=now)
    with local_client(app, client=LOOPBACK) as parent:
        parent.headers[TOKEN_HEADER] = _parent_token(app, now)
        cid, sid = _start_playing(parent)
        # These names are each protected by a distinct event reference. Include an older
        # approved scene so keeping just the current main image is insufficient.
        approved = []
        for _ in range(2):
            image = _make_one(parent, app, sid)
            parent.post(f"/api/sessions/{sid}/images/{image}/approve").raise_for_status()
            approved.append(image)
        pending = _make_one(parent, app, sid)
        avatar = "img-123456789abc.jpg"
        (app.state.engine.paths.images_dir(cid, sid) / avatar).write_bytes(b"saved")
        append_event(
            parent,
            cid,
            sid,
            "avatar_approved",
            {"character_id": "captain-pebble", "seat": "p1", "image_id": avatar},
        )
        kept = {*approved, pending, avatar}
        # As a crashed server leaves things: a requested picture with no result (its job never
        # recorded), a half-written staging file and a job folder with contents.
        seq = _state(parent)["version"] + 1
        job_id = f"job-{seq}"
        append_event(
            parent,
            cid,
            sid,
            "image_requested",
            {"job_id": job_id, "purpose": "scene", "prompt": "x"},
        )
        images = _images_dir(app, cid, sid)
        staging = images / f"{STAGING_PREFIX}deadbeef{STAGING_SUFFIX}"
        staging.write_bytes(b"half a picture")
        work_root = _work_root(app)
        leftover = make_job_dir(work_root, "job-99")
        (job_run_dir(leftover) / "nested").mkdir(parents=True)
        (job_run_dir(leftover) / "nested" / "picture.png").write_bytes(b"x")
        (images / "img-012345678abc.jpg").write_bytes(b"orphan")
        assert _state(parent)["open_jobs"] == [job_id]
    restarted = make_app(settings, fake_clock, auth_now=now)
    with local_client(restarted, client=LOOPBACK) as parent2:
        parent2.headers[TOKEN_HEADER] = _parent_token(restarted, now)
        events = read_events(restarted, cid, sid)
        results = [
            e for e in events if e["type"] == "image_failed" and e["data"]["job_id"] == job_id
        ]
        assert [e["data"] for e in results] == [{"job_id": job_id, "reason": "restart"}]
        assert not staging.exists()
        assert not leftover.exists()
        assert list(work_root.iterdir()) == []
        assert {p.name for p in images.iterdir()} == kept
        assert _state(parent2)["open_jobs"] == []


def test_c13_startup_cleanup_removes_only_job_folders_and_staging_files(tmp_path: Path) -> None:
    paths = DataPaths(tmp_path / "data")
    work = tmp_path / "work"
    leftover = make_job_dir(work, "job-1")
    (job_run_dir(leftover) / "a.png").write_bytes(b"1")
    images = paths.images_dir("adventure-1", "session-001")
    images.mkdir(parents=True)
    keep = images / "img-0123456789ab.jpg"
    keep.write_bytes(b"kept")
    (images / f"{STAGING_PREFIX}1{STAGING_SUFFIX}").write_bytes(b"gone")
    removed = startup_cleanup(paths, work, [("adventure-1", "session-001")])
    assert removed == 2
    assert keep.read_bytes() == b"kept"
    assert sorted(p.name for p in images.iterdir()) == [keep.name]
    assert list(work.iterdir()) == []


def test_job_marker_exists_before_the_run_folder_is_created(tmp_path, monkeypatch):
    mkdir = os.mkdir
    observed = []

    def check_order(path, *args, **kwargs):
        path = Path(path)
        if path.name == "run":
            observed.append((path.parent / ".dnd-image-job").read_text(encoding="ascii"))
        return mkdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "mkdir", check_order)
    make_job_dir(tmp_path, "job-12")
    assert observed == ["job-12"]


def test_cleanup_keeps_marker_until_all_job_outputs_are_gone(tmp_path, monkeypatch):
    from dnd.ai import image_jobs

    root = make_job_dir(tmp_path, "job-42")
    (root / "run" / "output").write_text("test")
    unlink_entry = image_jobs._unlink_entry
    order = []

    def observe(path):
        order.append(path.name)
        unlink_entry(path)

    monkeypatch.setattr(image_jobs, "_unlink_entry", observe)
    remove_job_dir(root, tmp_path)
    assert order == ["output", ".dnd-image-job"]


def test_c18_a_job_folder_is_named_by_its_job_and_carries_its_marker(tmp_path: Path) -> None:
    work = tmp_path / "work"
    job_dir = make_job_dir(work, "job-42")
    assert job_dir.parent == work
    assert re.fullmatch(r"job-42-[0-9a-f]{8}", job_dir.name)
    assert (job_dir / ".dnd-image-job").read_text(encoding="ascii") == "job-42"
    assert JOB_MARKER_NAME == ".dnd-image-job"
    # The provider gets a fresh, empty folder inside it.
    assert job_run_dir(job_dir) == job_dir / "run"
    assert list(job_run_dir(job_dir).iterdir()) == []
    assert sorted(p.name for p in job_dir.iterdir()) == [".dnd-image-job", "run"]
    assert make_job_dir(work, "job-42") != job_dir  # a second folder for the same job is new
    with pytest.raises(InvalidIdError):
        make_job_dir(work, "../job-1")


def _make_junction(link: Path, target: Path) -> bool:
    """A directory junction (Windows) or symbolic link (elsewhere); False if not possible."""
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError:
        return False
    return True


def test_c18_startup_cleanup_leaves_everything_that_is_not_a_marked_job_folder(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # The work folder pointed at a shared folder (DND_WORK_DIR misconfigured): only the real
    # leftover job folder may go.
    paths = DataPaths(tmp_path / "data")
    work = tmp_path / "shared"
    work.mkdir()
    photos = work / "MyPhotos"
    photos.mkdir()
    (photos / "holiday.jpg").write_bytes(b"precious")
    notes = work / "notes.txt"
    notes.write_text("keep")
    lone_file = work / "job-3-0123abcd"  # a file with a job folder's name
    lone_file.write_text("keep")
    no_marker = work / "job-5-0123abcd"  # the right name, no marker
    no_marker.mkdir()
    (no_marker / "keep.txt").write_text("keep")
    wrong_marker = work / "job-6-0123abcd"  # the right name, a marker for another job
    wrong_marker.mkdir()
    (wrong_marker / JOB_MARKER_NAME).write_text("job-7", encoding="ascii")
    (wrong_marker / "keep.txt").write_text("keep")
    marker_folder = work / "job-8-0123abcd"  # the marker name is a folder, not a file
    (marker_folder / JOB_MARKER_NAME).mkdir(parents=True)
    wrong_name = work / "job-9-leftover"  # a marker, but not the job-folder name pattern
    wrong_name.mkdir()
    (wrong_name / JOB_MARKER_NAME).write_text("job-9", encoding="ascii")
    (wrong_name / "keep.txt").write_text("keep")
    # A link named and marked like a job folder: never followed, its target untouched.
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / JOB_MARKER_NAME).write_text("job-11", encoding="ascii")
    (target / "keep.txt").write_text("keep")
    link = work / "job-11-0123abcd"
    linked = _make_junction(link, target)
    leftover = make_job_dir(work, "job-12")
    (job_run_dir(leftover) / "nested").mkdir()
    (job_run_dir(leftover) / "nested" / "picture.png").write_bytes(b"x")

    with caplog.at_level(logging.INFO, logger="dnd.ai.image_jobs"):
        removed = startup_cleanup(paths, work, [])

    assert removed == 1
    assert not leftover.exists()
    assert (photos / "holiday.jpg").read_bytes() == b"precious"
    assert notes.read_text() == "keep"
    assert lone_file.read_text() == "keep"
    assert (no_marker / "keep.txt").read_text() == "keep"
    assert (wrong_marker / "keep.txt").read_text() == "keep"
    assert (marker_folder / JOB_MARKER_NAME).is_dir()
    assert (wrong_name / "keep.txt").read_text() == "keep"
    assert (target / "keep.txt").read_text() == "keep"
    assert (target / JOB_MARKER_NAME).read_text(encoding="ascii") == "job-11"
    expected = {"MyPhotos", "notes.txt", "job-3-0123abcd", "job-5-0123abcd", "job-6-0123abcd"}
    expected |= {"job-8-0123abcd", "job-9-leftover"}
    if linked:
        assert os.path.lexists(link)
        expected.add(link.name)
    assert {p.name for p in work.iterdir()} == expected
    # What was left alone is reported once.
    skipped = [r for r in caplog.records if "left" in r.getMessage() and "alone" in r.getMessage()]
    assert len(skipped) == 1
    if not linked:
        pytest.skip("this account cannot make a junction or symbolic link (rest checked)")


def test_c18_a_marked_job_folder_reached_through_a_linked_work_entry_is_not_a_job_dir(
    tmp_path: Path,
) -> None:
    work = tmp_path / "work"
    real = make_job_dir(tmp_path / "other", "job-2")
    work.mkdir()
    link = work / real.name
    if not _make_junction(link, real):
        pytest.skip("this account cannot make a junction or symbolic link")
    with os.scandir(work) as scan:
        entries = list(scan)
    assert [is_job_dir(e) for e in entries] == [False]
    assert startup_cleanup(DataPaths(tmp_path / "data"), work, []) == 0
    assert (real / JOB_MARKER_NAME).read_text(encoding="ascii") == "job-2"


def test_remove_job_dir_refuses_folders_outside_the_work_root(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    with pytest.raises(ValueError):
        remove_job_dir(outside, work)
    with pytest.raises(ValueError):
        remove_job_dir(work, work)
    assert (outside / "keep.txt").read_text() == "keep"


# --- C14: shutdown kills a running job's process tree ---------------------------------------------


def test_c14_stopping_the_server_mid_job_kills_the_tool_tree_and_leaves_no_files(
    settings: Settings, fake_clock: Callable[[], str], now: FakeNow, tmp_path: Path
) -> None:
    pid_file = tmp_path / "pids.txt"
    child_pid_file = tmp_path / "child.txt"
    tool = make_tool(tmp_path / "tools", "codex-stand-in", tree_tool_body(pid_file, child_pid_file))
    provider = CodexImageProvider(executable=tool, timeout_s=120)
    app = make_app(settings, fake_clock, auth_now=now, image_provider=provider)
    pids: list[int] = []
    try:
        with local_client(app, client=LOOPBACK) as parent:
            parent.headers[TOKEN_HEADER] = _parent_token(app, now)
            cid, sid = _start_playing(parent)
            job_id = _request(parent, sid)["job_id"]
            pids = read_pids(pid_file, 2) + read_pids(child_pid_file, 1)
            stopping = time.monotonic()
        # Leaving the block ran the lifespan shutdown.
        assert time.monotonic() - stopping < 30
        assert wait_dead(pids) == [], "a picture tool process survived the shutdown"
        assert list(_images_dir(app, cid, sid).iterdir()) == []
        assert list(_work_root(app).iterdir()) == []
        failed = [e["data"] for e in read_events(app, cid, sid) if e["type"] == "image_failed"]
        assert failed == [{"job_id": job_id, "reason": "cancelled"}]
    finally:
        force_kill(pids)


def test_c14_waiting_jobs_end_without_running_at_shutdown(
    settings: Settings, fake_clock: Callable[[], str], now: FakeNow
) -> None:
    provider = FakeImageProvider(behaviour="block")
    app = make_app(settings, fake_clock, auth_now=now, image_provider=provider)
    with local_client(app, client=LOOPBACK) as parent:
        parent.headers[TOKEN_HEADER] = _parent_token(app, now)
        cid, sid = _start_playing(parent)
        job_ids = [_request(parent, sid)["job_id"] for _ in range(3)]
        assert provider.started.acquire(timeout=WAIT_S)
        assert provider.started.acquire(timeout=WAIT_S)
    reasons = {
        e["data"]["job_id"]: e["data"]["reason"]
        for e in read_events(app, cid, sid)
        if e["type"] == "image_failed"
    }
    assert set(reasons) == set(job_ids)
    assert sorted(reasons.values()) == ["cancelled", "cancelled", "shutdown"]
    assert len(provider.prompts) == 2
    assert list(_images_dir(app, cid, sid).iterdir()) == []


def test_requests_after_shutdown_began_are_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    _, sid = session
    assert parent.portal is not None
    parent.portal.call(app.state.image_jobs.shutdown)
    assert _err(parent.post(f"/api/sessions/{sid}/images/request")) == (503, "server_stopping")


def test_an_append_helper_closed_job_is_not_recorded_twice(
    app: FastAPI, parent: TestClient, session: tuple[str, str], provider: FakeImageProvider
) -> None:
    # A job whose result arrives after it was closed some other way records nothing and keeps
    # no file.
    cid, sid = session
    provider.behaviour = "block"
    job_id = _request(parent, sid)["job_id"]
    assert provider.started.acquire(timeout=WAIT_S)
    append_event(parent, cid, sid, "image_failed", {"job_id": job_id, "reason": "restart"})
    provider.release.set()
    _wait_idle(parent, app)
    results = [
        e for e in read_events(app, cid, sid) if e["type"] in ("image_ready", "image_failed")
    ]
    assert len(results) == 1
    assert list(_images_dir(app, cid, sid).iterdir()) == []


@pytest.mark.parametrize("mode", ["temporary", "permanent", "unlink"])
def test_store_time_denial_maps_to_job_result(mode, parent, app, session, monkeypatch, caplog):
    from types import SimpleNamespace

    from dnd.storage import images

    cid, sid = session
    source = None

    def remember(path):
        nonlocal source
        source = path

    app.state.image_jobs.provider.before_return = remember
    waits = []
    monkeypatch.setattr(images, "time", SimpleNamespace(sleep=waits.append))
    original_open, original_unlink = Path.open, Path.unlink

    def open_file(path, *args, **kwargs):
        if path == source and (mode == "permanent" or (mode == "temporary" and not waits)):
            raise PermissionError("FixtureMachine/FixtureAccount")
        return original_open(path, *args, **kwargs)

    def unlink_file(path, *args, **kwargs):
        if path == source and mode == "unlink":
            raise PermissionError("locked")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_file)
    monkeypatch.setattr(Path, "unlink", unlink_file)

    # Simulated diagnostic process returns only flags on success. Sensitive stderr is ignored.
    def diagnostic(command, **kwargs):
        assert command[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]
        assert kwargs["env"]["DND_DIAGNOSTIC_FILE"] == str(source)
        return SimpleNamespace(
            stdout="False\nTrue\n", stderr="FixtureMachine/FixtureAccount", returncode=0
        )

    monkeypatch.setattr(
        images, "subprocess", SimpleNamespace(run=diagnostic, TimeoutExpired=TimeoutError)
    )
    _request(parent, sid)
    _wait_idle(parent, app)
    event = read_events(app, cid, sid)[-1]
    if mode == "permanent":
        assert event["type"] == "image_failed"
        assert event["data"]["reason"] == "no_picture"
        assert waits == [0.1, 0.2, 0.4, 0.8, 1.5, 2.0]
        assert "picture.png: denied after 5s" in caplog.text
        if os.name == "nt":
            assert "current account owns file=no; read access=yes" in caplog.text
        assert "FixtureMachine" not in caplog.text and "FixtureAccount" not in caplog.text
    else:
        assert event["type"] == "image_ready"
        assert waits == ([0.1] if mode == "temporary" else [])


def test_picture_configuration_values():
    from dnd import config

    assert config.MAX_REFERENCE_BYTES == 15 * 1024 * 1024
    assert config.AVATAR_IMAGE_EDGE == 512
    assert config.READ_RETRY_DELAYS_S == (0.1, 0.2, 0.4, 0.8, 1.5, 2.0)
    assert config.PICTURE_TIMER_PERIOD_S == 1
