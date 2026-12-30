"""Avatar requests use the real HTTP approval and file gates with a fake provider."""

import io
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from dnd.ai.codex_cli import (
    MAX_GENERATED_PATHS,
    build_command,
    find_generated_paths,
    find_job_picture,
)
from dnd.ai.providers import ImageProviderError
from dnd.core.auth import TOKEN_HEADER
from helpers import local_client, open_session, pair_child, read_events
from test_image_jobs import _state, _wait_idle
from test_image_jobs import app as app
from test_image_jobs import now as now
from test_image_jobs import parent as parent
from test_image_jobs import provider as provider


def test_lobby_avatar_redo_approval_and_seat_scope(
    app: FastAPI, parent: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, sid = open_session(parent, players=("Child A", "Child B"))
    players = f"/api/sessions/{sid}/players"
    avatar = f"{players}/p1/avatar"
    parent.post(f"{players}/p1/character", json={"character_name": "Brumplefin"}).raise_for_status()
    child = local_client(app)
    child.headers[TOKEN_HEADER] = pair_child(app, parent, "p1")
    other = local_client(app)
    other.headers[TOKEN_HEADER] = pair_child(app, parent, "p2")
    assert child.post(avatar).status_code == 403
    assert parent.post(f"{players}/p2/avatar").status_code == 409
    assert child.put("/api/settings", json={"pictures_paused": True}).status_code == 403
    queue = app.state.image_jobs
    queue.max_open = 0
    assert parent.post(avatar).status_code == 409
    queue.max_open = 24
    assert parent.post(avatar).status_code == 202
    _wait_idle(parent, app)
    old = _state(parent)["pending_images"][0]["image_id"]
    decisions = f"/api/sessions/{sid}/images"
    assert parent.post(f"{decisions}/{old}/reject").status_code == 200
    source = io.BytesIO()
    Image.new("RGB", (720, 500), "yellow").save(source, format="PNG")
    run_files = []
    app.state.image_jobs.provider.before_return = lambda path: run_files.extend(
        p.name for p in path.parent.iterdir()
    )
    response = parent.post(avatar, files={"reference": ("x.png", source.getvalue(), "image/png")})
    assert response.status_code == 202, response.text
    _wait_idle(parent, app)
    assert "reference.jpg" in run_files
    pending = _state(parent)["pending_images"]
    new = pending[0]["image_id"]
    assert pending == [{"purpose": "avatar", "seat": "p1", "image_id": new}] and new != old
    url = f"/api/files/{cid}/{sid}/{new}"
    saved = f"/api/files/{cid}/characters/brumplefin"
    assert child.get("/api/child/view").json()["me"]["avatar_url"] is None
    for client in (child, other):
        assert client.get(url).status_code == 403
        assert client.get(saved).status_code == 403
        assert client.post(f"{decisions}/{new}/approve").status_code == 403
    assert parent.post(f"{decisions}/{new}/approve").status_code == 200
    assert [e["type"] for e in read_events(app, cid, sid)[-2:]] == [
        "image_approved",
        "avatar_approved",
    ]
    assert child.get("/api/child/view").json()["me"]["avatar_url"] == url
    assert _state(parent)["main_image_id"] is None
    peek = app.state.engine.peek_state

    def own_campaign_only(campaign, session):
        assert campaign == cid, "A child request must not read another campaign"
        return peek(campaign, session)

    monkeypatch.setattr(app.state.engine, "peek_state", own_campaign_only)
    assert child.get("/api/files/elsewhere/characters/brumplefin").status_code == 403
    assert child.get(f"/api/files/{cid}/characters/velmip").status_code == 403
    data = child.get(url).content
    assert Image.open(io.BytesIO(data)).size == (512, 341)
    assert child.get(saved).content == parent.get(saved).content == data
    assert other.get(url).status_code == other.get(saved).status_code == 403
    assert parent.get(f"/api/files/{cid}/{sid}/{old}").status_code == 404
    parent.post(f"{players}/p1/character", json={"character_name": "Velmip"}).raise_for_status()
    assert child.get(url).status_code == child.get(saved).status_code == 403
    assert parent.portal is not None
    parent.portal.call(queue.shutdown)
    assert parent.post(avatar).status_code == 503


def test_reject_invalid_and_oversize_reference(parent: TestClient, app: FastAPI) -> None:
    cid, sid = open_session(parent, players=("Child A",))
    route = f"/api/sessions/{sid}/players/p1"
    parent.post(f"{route}/character", json={"character_name": "Wibblen"}).raise_for_status()
    source = io.BytesIO()
    Image.new("RGB", (32, 32)).save(source, format="PNG")
    oversized = source.getvalue().ljust(15 * 1024 * 1024 + 1, b"0")
    for payload, status in [(b"not an image", 415), (oversized, 413)]:
        assert (
            parent.post(f"{route}/avatar", files={"reference": ("x.png", payload)}).status_code
            == status
        )
    assert not any(e["type"] == "image_requested" for e in read_events(app, cid, sid))


def test_reference_fallback_and_stale_character(
    app: FastAPI, parent: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = open_session(parent, players=("Child A",))
    route = f"/api/sessions/{sid}/players/p1"
    parent.post(f"{route}/character", json={"character_name": "Glavven"}).raise_for_status()
    fake = app.state.image_jobs.provider
    generate = fake.generate
    attempts = []

    def attempt(prompt, folder, cancel):
        reference = (folder / "reference.jpg").exists()
        attempts.append(reference)
        if reference:
            raise ImageProviderError("tool_failed", "attachment unavailable")
        return generate(prompt, folder, cancel)

    monkeypatch.setattr(fake, "generate", attempt)
    source = io.BytesIO()
    Image.new("RGB", (32, 32)).save(source, format="PNG")
    parent.post(
        f"{route}/avatar", files={"reference": ("x.png", source.getvalue())}
    ).raise_for_status()
    _wait_idle(parent, app)
    assert attempts == [True, False]
    assert "Glavven" in fake.prompts[0]
    image = _state(parent)["pending_images"][0]["image_id"]
    parent.post(f"{route}/character", json={"character_name": "Ploonka"}).raise_for_status()
    assert parent.post(f"/api/sessions/{sid}/images/{image}/approve").status_code == 409


def test_reference_is_an_input_and_candidate_cap_is_fifty(tmp_path: Path) -> None:
    root = tmp_path / "generated_images"
    candidates = [str(root / f"{n}.png") for n in range(55)]
    assert MAX_GENERATED_PATHS == 50
    assert find_generated_paths(" ".join(candidates), root) == candidates[:50]
    Image.new("RGB", (40, 40)).save(tmp_path / "reference.jpg")
    assert find_job_picture(tmp_path) is None
    assert build_command("codex", tmp_path, reference=True)[-3:] == ["-i", "reference.jpg", "-"]
