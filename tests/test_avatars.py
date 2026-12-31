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


@pytest.fixture
def lobby(parent):
    cid, sid = open_session(parent, players=("Child A", "Child B"))
    parent.post(
        f"/api/sessions/{sid}/players/p1/character", json={"character_name": "Brumplefin"}
    ).raise_for_status()
    return cid, sid


def device(parent, app, seat):
    client = local_client(app)
    client.headers[TOKEN_HEADER] = pair_child(app, parent, seat)
    return client


def request_picture(parent, app, sid, *, seat="p1", reference=None, redo=None):
    route = f"/api/sessions/{sid}/players/{seat}/avatar"
    response = parent.post(
        route,
        params={"redo": redo} if redo else {},
        files={"reference": ("sketch.png", reference)} if reference is not None else None,
    )
    assert response.status_code == 202, response.text
    _wait_idle(parent, app)
    return next(p["image_id"] for p in _state(parent)["pending_images"] if p["seat"] == seat)


def sketch():
    source = io.BytesIO()
    Image.new("RGB", (720, 500), "yellow").save(source, format="PNG")
    return source.getvalue()


def test_avatar_decision_is_required_and_seat_scoped(lobby, parent, app, monkeypatch):
    cid, sid = lobby
    child = device(parent, app, "p1")
    other = device(parent, app, "p2")
    image = request_picture(parent, app, sid)
    url = f"/api/files/{cid}/{sid}/{image}"
    saved = f"/api/files/{cid}/characters/brumplefin"
    approve = f"/api/sessions/{sid}/images/{image}/approve"
    assert child.get("/api/child/view").json()["me"]["avatar_url"] is None
    for client in (child, other):
        assert client.get(url).status_code == client.get(saved).status_code == 403
        assert client.post(approve).status_code == 403
    parent.post(approve).raise_for_status()
    assert [e["type"] for e in read_events(app, cid, sid)[-2:]] == [
        "image_approved",
        "avatar_approved",
    ]
    assert child.get("/api/child/view").json()["me"]["avatar_url"] == url
    assert child.get(url).content == child.get(saved).content
    assert other.get(url).status_code == other.get(saved).status_code == 403
    assert _state(parent)["main_image_id"] is None
    peek = app.state.engine.peek_state

    def own_campaign_only(campaign, session):
        assert campaign == cid
        return peek(campaign, session)

    monkeypatch.setattr(app.state.engine, "peek_state", own_campaign_only)
    assert child.get("/api/files/elsewhere/characters/brumplefin").status_code == 403
    assert child.get(f"/api/files/{cid}/characters/velmip").status_code == 403
    parent.post(
        f"/api/sessions/{sid}/players/p1/character", json={"character_name": "Velmip"}
    ).raise_for_status()
    assert child.get(url).status_code == child.get(saved).status_code == 403


def test_approved_avatar_is_saved_in_existing_character_record(lobby, parent, app):
    import json

    cid, sid = lobby
    paths = app.state.engine.paths
    record = paths.character_file(cid, "brumplefin")
    record.write_text('{"description":"blue spots"}')
    image = request_picture(parent, app, sid)
    parent.post(f"/api/sessions/{sid}/images/{image}/approve").raise_for_status()
    assert json.loads(record.read_text()) == {
        "description": "blue spots",
        "name": "Brumplefin",
        "character_id": "brumplefin",
        "avatar": "brumplefin.jpg",
    }
    saved = paths.character_avatar(cid, "brumplefin")
    assert Image.open(saved).size == (512, 341)
    assert saved.read_bytes() == parent.get(f"/api/files/{cid}/characters/brumplefin").content


def test_avatar_requires_a_character_capacity_and_running_queue(lobby, parent, app):
    _, sid = lobby
    base = f"/api/sessions/{sid}/players"
    queue = app.state.image_jobs
    assert parent.post(f"{base}/p2/avatar").status_code == 409
    queue.max_open = 0
    assert parent.post(f"{base}/p1/avatar").status_code == 409
    assert parent.portal is not None
    parent.portal.call(queue.shutdown)
    queue.max_open = 24
    assert parent.post(f"{base}/p1/avatar").status_code == 503
    assert (
        device(parent, app, "p1").put("/api/settings", json={"pictures_paused": True}).status_code
        == 403
    )


def test_only_one_open_or_pending_avatar_per_seat(lobby, parent, app):
    _, sid = lobby
    queue = app.state.image_jobs
    queue.provider.behaviour = "block"
    route = f"/api/sessions/{sid}/players/p1/avatar"
    assert parent.post(route).status_code == 202
    try:
        assert parent.get("/api/sessions/current").json()["open_avatar_seats"] == ["p1"]
        res = parent.post(route)
        assert (res.status_code, res.json()["error"]["code"]) == (409, "avatar_in_progress")
    finally:
        queue.provider.release.set()
    _wait_idle(parent, app)
    res = parent.post(route)
    assert (res.status_code, res.json()["error"]["code"]) == (409, "avatar_pending")
    assert len(queue.provider.prompts) == len(_state(parent)["pending_images"]) == 1


@pytest.mark.parametrize("final_action", ["approve", "reject", "character"])
def test_redo_reuses_private_reference_until_decision_or_character_change(
    lobby, parent, app, final_action
):
    cid, sid = lobby
    paths = app.state.engine.paths
    folder = paths.session_dir(cid, sid)
    run_refs = []

    def observe(output):
        ref = output.parent / "reference.jpg"
        run_refs.append(ref.read_bytes())
        assert Image.open(ref).size == (512, 356)

    app.state.image_jobs.provider.before_return = observe
    old = request_picture(parent, app, sid, reference=sketch())
    assert len(list(folder.glob("avatar-ref-*.jpg"))) == 1
    new = request_picture(parent, app, sid, redo=old)
    assert run_refs[0] == run_refs[1]
    assert new != old
    assert _state(parent)["pending_images"] == [
        {
            "purpose": "avatar",
            "seat": "p1",
            "image_id": new,
            "title": "Brumplefin",
            "requested_at": read_events(app, cid, sid)[-2]["ts"],
            "origin": "parent",
        }
    ]
    assert parent.get(f"/api/files/{cid}/{sid}/{old}").status_code == 404
    assert len(list(folder.glob("avatar-ref-*.jpg"))) == 1
    if final_action == "character":
        parent.post(
            f"/api/sessions/{sid}/players/p1/character", json={"character_name": "Velmip"}
        ).raise_for_status()
    else:
        parent.post(f"/api/sessions/{sid}/images/{new}/{final_action}").raise_for_status()
    assert list(folder.glob("avatar-ref-*.jpg")) == []


def test_party_device_sees_approved_portraits_for_both_seats(parent, app):
    from helpers import PARTY_OPTIONS

    cid, sid = open_session(parent, options=PARTY_OPTIONS, players=("Child A", "Child B"))
    party = device(parent, app, "party")
    ids = []
    for seat, character in [("p1", "Brumplefin"), ("p2", "Velmip")]:
        parent.post(
            f"/api/sessions/{sid}/players/{seat}/character", json={"character_name": character}
        ).raise_for_status()
        image = request_picture(parent, app, sid, seat=seat)
        url = f"/api/files/{cid}/{sid}/{image}"
        saved = f"/api/files/{cid}/characters/{character.lower()}"
        assert party.get(url).status_code == party.get(saved).status_code == 403
        parent.post(f"/api/sessions/{sid}/images/{image}/approve").raise_for_status()
        ids.append((url, saved))
    assert [p["avatar_url"] for p in party.get("/api/child/view").json()["party"]] == [
        u for u, _ in ids
    ]
    for url, saved in ids:
        assert party.get(url).status_code == party.get(saved).status_code == 200


def test_reference_exactly_fifteen_mib_is_accepted(lobby, app, parent):
    _, sid = lobby
    request_picture(parent, app, sid, reference=sketch().ljust(15 * 1024 * 1024, b"0"))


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


@pytest.mark.parametrize(
    ("attached", "reason", "count"),
    [
        (True, "tool_failed", 2),
        (True, "no_picture", 2),
        (True, "timeout", 1),
        (True, "cancelled", 1),
        (False, "tool_failed", 1),
        (False, "no_picture", 1),
    ],
)
def test_reference_fallback_policy(lobby, app, parent, monkeypatch, attached, reason, count):
    cid, sid = lobby
    calls = []

    def fail(prompt, folder, cancel):
        calls.append((folder / "reference.jpg").exists())
        raise ImageProviderError(reason, "fake failure")

    monkeypatch.setattr(app.state.image_jobs.provider, "generate", fail)
    files = {"reference": ("ref.png", sketch())} if attached else None
    parent.post(f"/api/sessions/{sid}/players/p1/avatar", files=files).raise_for_status()
    _wait_idle(parent, app)
    assert calls == ([attached, False] if count == 2 else [attached])
    assert read_events(app, cid, sid)[-1]["data"]["reason"] == reason


def test_reference_is_an_input_and_candidate_cap_is_fifty(tmp_path: Path) -> None:
    root = tmp_path / "generated_images"
    candidates = [str(root / f"{n}.png") for n in range(55)]
    assert MAX_GENERATED_PATHS == 50
    assert find_generated_paths(" ".join(candidates), root) == candidates[:50]
    Image.new("RGB", (40, 40)).save(tmp_path / "reference.jpg")
    assert find_job_picture(tmp_path) is None
    assert build_command("codex", tmp_path, reference=True)[-3:] == ["-i", "reference.jpg", "-"]


def upload_transport(app, parent, route, token, chunks, headers=()):
    """Drive the in-process app and count receives, without a network or real upload."""
    received = []
    messages = []

    async def receive():
        i = len(received)
        received.append(i)
        return {"type": "http.request", "body": chunks[i], "more_body": i + 1 < len(chunks)}

    async def send(message):
        messages.append(message)

    fields = [
        (b"host", b"127.0.0.1:8420"),
        (b"content-type", b"multipart/form-data; boundary=fixture"),
    ]
    if token:
        fields.append((b"x-dnd-token", token.encode()))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": route,
        "query_string": b"",
        "headers": fields + list(headers),
        "server": ("127.0.0.1", 8420),
        "client": ("127.0.0.1", 10000),
        "root_path": "",
    }
    parent.portal.call(app, scope, receive, send)
    return messages[0]["status"], len(received)


@pytest.mark.parametrize("scope", ["anonymous", "child", "parent"])
def test_upload_refuses_before_receiving_body(lobby, app, parent, scope):
    _, sid = lobby
    token = (
        pair_child(app, parent, "p1")
        if scope == "child"
        else parent.headers[TOKEN_HEADER]
        if scope == "parent"
        else None
    )
    status = {"anonymous": 401, "child": 403, "parent": 413}[scope]
    length = [(b"content-length", b"20000000")] if scope == "parent" else []
    assert upload_transport(
        app, parent, f"/api/sessions/{sid}/players/p1/avatar", token, [], length
    ) == (status, 0)


@pytest.mark.parametrize("headers", [[], [(b"content-length", b"1")]])
def test_stream_limit_stops_reading_even_without_an_accurate_length(
    lobby, app, parent, monkeypatch, headers
):
    from dnd.api import players

    monkeypatch.setattr(players, "MAX_REFERENCE_BYTES", 128)
    _, sid = lobby
    chunks = [
        b'--fixture\r\nContent-Disposition: form-data; name="reference"; filename="x"\r\n\r\n',
        b"a" * 128,
        b"b",
        b"unused",
        b"\r\n--fixture--\r\n",
    ]
    assert upload_transport(
        app,
        parent,
        f"/api/sessions/{sid}/players/p1/avatar",
        parent.headers[TOKEN_HEADER],
        chunks,
        headers,
    ) == (413, 3)


def test_wire_cap_includes_form_framing(lobby, app, parent, monkeypatch):
    from dnd.api import players

    monkeypatch.setattr(players, "MAX_REFERENCE_BYTES", 128)
    monkeypatch.setattr(players, "MULTIPART_OVERHEAD_BYTES", 32)
    _, sid = lobby
    chunks = [b"--fixture\r\n", b"h" * 160, b"unused"]
    result = upload_transport(
        app,
        parent,
        f"/api/sessions/{sid}/players/p1/avatar",
        parent.headers[TOKEN_HEADER],
        chunks,
    )
    assert result == (413, 2)


def test_stale_redo_preserves_current_reference(lobby, app, parent):
    cid, sid = lobby
    image = request_picture(parent, app, sid, reference=sketch())
    route = f"/api/sessions/{sid}/players/p1/avatar"
    res = parent.post(route, params={"redo": "img-0123456789ab.jpg"})
    assert (res.status_code, res.json()["error"]["code"]) == (409, "image_not_pending")
    assert [p["image_id"] for p in _state(parent)["pending_images"]] == [image]
    folder = app.state.engine.paths.session_dir(cid, sid)
    assert len(list(folder.glob("avatar-ref-*.jpg"))) == 1


def test_redo_is_scoped_to_the_seat_with_the_pending_avatar(lobby, app, parent):
    cid, sid = lobby
    seats = f"/api/sessions/{sid}/players"
    parent.post(f"{seats}/p2/character", json={"character_name": "Velmip"}).raise_for_status()
    second = request_picture(parent, app, sid, seat="p2", reference=sketch())
    folder = app.state.engine.paths.session_dir(cid, sid)
    (reference,) = folder.glob("avatar-ref-*.jpg")
    saved = reference.read_bytes()

    first = request_picture(parent, app, sid, seat="p1")
    requests = [e for e in read_events(app, cid, sid) if e["type"] == "image_requested"]
    pending = [
        {
            "purpose": "avatar",
            "seat": seat,
            "image_id": image,
            "title": title,
            "requested_at": request["ts"],
            "origin": "parent",
        }
        for seat, image, title, request in (
            ("p2", second, "Velmip", requests[0]),
            ("p1", first, "Brumplefin", requests[1]),
        )
    ]
    assert _state(parent)["pending_images"] == pending
    events = read_events(app, cid, sid)
    response = parent.post(f"{seats}/p1/avatar", params={"redo": second})
    assert (response.status_code, response.json()["error"]["code"]) == (409, "image_not_pending")
    assert read_events(app, cid, sid) == events
    assert _state(parent)["pending_images"] == pending
    assert reference.read_bytes() == saved
